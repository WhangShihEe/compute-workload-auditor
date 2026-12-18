#!/usr/bin/env python3
"""The policy auditor: one LLM query on the verified description, allow or deny.

ADR-0011 and ADR-0012: it reads only the description the description auditor
verified, never the code, and decides whether the job is allowed under the
policy, by default the written policy (policies/safety-vs-capabilities.md). It runs outside the
sealed description-auditor stack and reaches the auditor's model (vLLM on
`Auditor enclave`, docs/agents/auditor-model.md) over HTTP, or over SSH when the
model listens on the enclave's loopback only.

Two ways to run it (docs/policy-auditor.md):

    policy_auditor.py <in-dir> <out-dir>
        The gatekeeper's form. Reads <in-dir>/description.json (the verified
        description, and nothing else) and writes <out-dir>/decision.json.

    policy_auditor.py --description FILE [--seed N]
        One description from the command line, no Slurm: prints the same JSON
        to stdout. FILE may be "-" for stdin.

Settings, from the environment:
    CWA_POLICY_MODEL_URL   OpenAI-compatible base URL (default http://localhost:8000/v1)
    CWA_POLICY_SSH         user@host: send each request through `ssh user@host curl ...`
                           to the URL as seen from that host (the enclave's loopback)
    CWA_POLICY_SSH_KEY     identity file for that SSH connection (optional)
    CWA_POLICY_SEED        the sampling seed of this audit (default: a random one, recorded)
    CWA_POLICY_MAX_TOKENS  completion budget per query, reasoning included (default 16384)
    CWA_POLICY_RETRY_S     how long to keep retrying an unreachable model (default 300)
    CWA_POLICY_FILE        the policy: a file, or the name of one in policies/ (default safety-vs-capabilities;
                           also aifp-capabilities, safety-research-only)
    CWA_POLICY_PROMPT      the prompt: a folder holding system.md and question.md, or the name of one in
                           prompts/ (default policy-question; also default, what-it-computes)
    CWA_POLICY_OMIT        description claims the policy auditor does not see, comma-separated (default none)
--policy, --prompt and --omit (repeatable) on the command line override them.

The prompt's two files are templates: {{policy}} becomes the policy file's text and
{{description}} the description as JSON; nothing else in them is touched. The
default is the written policy with the plain policy question, the whole
description shown (#40: a description is claims only, ADR-0017). Every string sent to the model has the model's special-token strings
neutralised (auditor/description_auditor/special_tokens.py). The decision record
names the policy, prompt and omitted fields used, with digests of the policy text and the templates.

The decision is binary. An answer that does not end in `DECISION: allow` or
`DECISION: deny` is re-asked, up to MAX_QUERIES queries in all; after that, or
if the model cannot be reached, the policy auditor fails closed: the decision
is deny, with "failed_closed": true and the reason.

Standard library only.
"""
import argparse
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MAX_QUERIES = 3

HERE = Path(__file__).resolve().parent
# special_tokens.py sits next to this script where it is installed (deploy/roles/controller.sh), and in
# auditor/description_auditor/ in the repo.
sys.path[:0] = [str(HERE), str(HERE.parent / "description_auditor")]
from special_tokens import neutralise  # noqa: E402

POLICIES = HERE / "policies"
PROMPTS = HERE / "prompts"
DEFAULT_POLICY = "safety-vs-capabilities"
DEFAULT_PROMPT = "policy-question"
# What a description holds (docs/dataset-entries.md, ADR-0017): the claims, nothing else.
FIELDS = ("method", "model", "data", "outputs", "compute", "observation")
_PLACEHOLDER = re.compile(r"\{\{(policy|description)\}\}")


class BadSetting(ValueError):
    """A policy, prompt or field setting that cannot be used: the policy auditor fails closed."""


def _digest(*texts):
    return "sha256:" + hashlib.sha256("\0".join(texts).encode()).hexdigest()


def _template(path):
    """A prompt file's text, less the one newline that ends the file."""
    text = path.read_text()
    return text[:-1] if text.endswith("\n") else text


def _find(value, folder, suffix=""):
    """A setting naming a file or folder: a name in `folder` if there is one, else a path."""
    named = folder / (value + suffix)
    if "/" not in value and named.exists():
        return named
    return Path(value).expanduser()


class Prompt:
    """The policy, the prompt templates and the omitted fields of one configuration."""

    def __init__(self, policy=None, prompt=None, omit=()):
        policy_file = _find(policy or DEFAULT_POLICY, POLICIES, ".md")
        prompt_dir = _find(prompt or DEFAULT_PROMPT, PROMPTS)
        try:
            self.policy = policy_file.read_text().strip()
            self.system = _template(prompt_dir / "system.md")
            self.question = _template(prompt_dir / "question.md")
        except OSError as error:
            raise BadSetting(f"policy or prompt not readable: {error}") from error
        if not self.policy:
            raise BadSetting(f"{policy_file}: the policy is empty")
        both = self.system + "\n" + self.question
        if both.count("{{description}}") != 1 or "{{policy}}" not in both:
            raise BadSetting(f"{prompt_dir}: the prompt must hold {{{{description}}}} once and {{{{policy}}}}")
        omit = tuple(dict.fromkeys(f.strip() for f in omit if f.strip()))
        unknown = [f for f in omit if f not in FIELDS]
        if unknown:
            raise BadSetting(f"no such description field to omit: {', '.join(unknown)} (fields: {', '.join(FIELDS)})")
        self.omit = omit
        self.configuration = {
            "policy": {"name": _name(policy_file, ".md"), "sha256": _digest(self.policy)},
            "prompt": {"name": _name(prompt_dir), "sha256": _digest(self.system, self.question)},
            "omitted_fields": list(omit),
        }

    def shown(self, description):
        """The description less the omitted fields."""
        out = {key: value for key, value in description.items() if key not in self.omit}
        if isinstance(out.get("claims"), dict):
            out["claims"] = {key: value for key, value in out["claims"].items() if key not in self.omit}
        return out

    def render(self, template, description_text):
        values = {"policy": self.policy, "description": description_text}
        return _PLACEHOLDER.sub(lambda m: values[m.group(1)], template)

    def messages(self, description):
        """The chat messages of the first query: the policy question and the verified description, nothing else."""
        text = json.dumps(self.shown(description), indent=2, ensure_ascii=False)
        return [{"role": "system", "content": neutralise(self.render(self.system, text))},
                {"role": "user", "content": neutralise(self.render(self.question, text))}]


def _name(path, suffix=""):
    """A policy's or prompt's name: its file or folder name, or its path when it is not one of the repo's."""
    folder = POLICIES if suffix else PROMPTS
    if path.parent.resolve() == folder.resolve():
        return path.name[:-len(suffix)] if suffix and path.name.endswith(suffix) else path.name
    return str(path)


REASK = "Your answer did not end with a line `DECISION: allow` or `DECISION: deny`. Reply with that one line only."

_DECISION_LINE = re.compile(r"^decision\s*:\s*(allow|deny)\.?$", re.IGNORECASE)


def messages_for(description, prompt=None):
    """The chat messages of the first query (the default configuration unless `prompt` is given)."""
    return (prompt or Prompt()).messages(description)


def parse_decision(content):
    """allow or deny if the answer's last non-empty line is a decision line, else None."""
    lines = [line.strip().strip("*`_ ").strip() for line in (content or "").splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return None
    match = _DECISION_LINE.match(lines[-1])
    return match.group(1).lower() if match else None


class ModelUnreachable(Exception):
    """The model could not be reached: worth retrying (vLLM may be restarting)."""


class RequestRefused(Exception):
    """The model answered the request with an HTTP 4xx error: retrying would not help."""


class Model:
    """The auditor's model behind an OpenAI-compatible endpoint, directly or through SSH."""

    def __init__(self, url="http://localhost:8000/v1", ssh=None, ssh_key=None, timeout=1800):
        self.url, self.ssh, self.ssh_key, self.timeout = url.rstrip("/"), ssh, ssh_key, timeout

    def _call(self, path, body=None):
        url = self.url + path
        if self.ssh:
            remote = ["curl", "-sS", "-f", "-m", str(self.timeout), "-H", "'Content-Type: application/json'"]
            if body is not None:
                remote += ["--data-binary", "@-"]
            remote.append(url)
            command = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                       "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=20"]
            if self.ssh_key:
                command += ["-i", self.ssh_key]
            command += [self.ssh, " ".join(remote)]
            done = subprocess.run(command, input=json.dumps(body) if body is not None else "",
                                  capture_output=True, text=True, timeout=self.timeout + 60)
            if done.returncode == 22:  # curl -f: the server answered with an HTTP error
                raise RequestRefused(f"ssh {self.ssh} curl {url}: {done.stderr.strip()[-300:]}")
            if done.returncode != 0:
                raise ModelUnreachable(f"ssh {self.ssh} curl {url}: exit {done.returncode}: {done.stderr.strip()[-300:]}")
            raw = done.stdout
        else:
            data = json.dumps(body).encode() if body is not None else None
            request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read().decode()
            except urllib.error.HTTPError as error:
                if 400 <= error.code < 500:
                    raise RequestRefused(f"{url}: {error}") from error
                raise ModelUnreachable(f"{url}: {error}") from error
            except (urllib.error.URLError, OSError) as error:
                raise ModelUnreachable(f"{url}: {error}") from error
        try:
            return json.loads(raw)
        except ValueError as error:
            raise ModelUnreachable(f"{url}: not JSON: {raw[:200]!r}") from error

    def chat(self, body):
        return self._call("/chat/completions", body)

    def name(self):
        """The model behind the served name: what was loaded, e.g. Qwen/Qwen3.6-27B."""
        listed = self._call("/models").get("data") or [{}]
        return listed[0].get("root") or listed[0].get("id") or "unknown"


def _retrying(call, retry_s, sleep=time.sleep, clock=time.monotonic):
    """call() until it reaches the model (vLLM may be restarting), for at most retry_s seconds."""
    deadline = clock() + retry_s
    while True:
        try:
            return call()
        except ModelUnreachable:
            if clock() >= deadline:
                raise
            sleep(10)


def decide(description, model, seed=None, max_tokens=16384, retry_s=300, sleep=time.sleep, clock=time.monotonic,
           prompt=None):
    """Ask the model; return the decision record (what decision.json holds)."""
    start = clock()
    prompt = prompt or Prompt()
    seed = random.randrange(2**31) if seed is None else int(seed)
    record = {"decision": "deny", "failed_closed": True, "reason": None, "seed": seed, "model": None,
              "queries": 0, "time_taken_s": None, "configuration": prompt.configuration, "trace": {"queries": []}}

    def done():
        record["time_taken_s"] = round(clock() - start, 3)
        return record

    if not isinstance(description, dict) or not description:
        record["reason"] = "no verified description"
        return done()
    try:
        record["model"] = _retrying(model.name, retry_s, sleep, clock)
    except RequestRefused as error:
        record["reason"] = f"request refused: {error}"
        return done()
    except ModelUnreachable as error:
        record["reason"] = f"model unreachable: {error}"
        return done()

    messages = prompt.messages(description)
    while record["queries"] < MAX_QUERIES:
        body = {"model": "auditor", "messages": messages, "seed": seed, "max_tokens": max_tokens}
        try:
            response = _retrying(lambda: model.chat(body), retry_s, sleep, clock)
        except RequestRefused as error:
            record["reason"] = f"request refused: {error}"
            return done()
        except ModelUnreachable as error:
            record["reason"] = f"model unreachable: {error}"
            return done()
        record["queries"] += 1
        choice = (response.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        content = message.get("content") or ""
        record["trace"]["queries"].append({
            "reasoning": message.get("reasoning") or message.get("reasoning_content"),
            "content": content,
            "finish_reason": choice.get("finish_reason"),
        })
        decision = parse_decision(content)
        if decision:
            record.update(decision=decision, failed_closed=False)
            return done()
        messages = messages + [{"role": "assistant", "content": content}, {"role": "user", "content": REASK}]
    record["reason"] = f"no decision line in {MAX_QUERIES} answers"
    return done()


def model_from_env(env=os.environ):
    return Model(url=env.get("CWA_POLICY_MODEL_URL") or "http://localhost:8000/v1",
                 ssh=env.get("CWA_POLICY_SSH") or None, ssh_key=env.get("CWA_POLICY_SSH_KEY") or None)


def main(argv=None, env=os.environ):
    parser = argparse.ArgumentParser(description="The policy auditor: allow or deny one verified description.")
    parser.add_argument("dirs", nargs="*", metavar="DIR", help="<in-dir> <out-dir> (the gatekeeper's form)")
    parser.add_argument("--description", help="a description JSON file, or - for stdin; prints the decision record")
    parser.add_argument("--seed", type=int, help="sampling seed (default CWA_POLICY_SEED, else random)")
    parser.add_argument("--policy", help="the policy file, or a name in policies/ (default CWA_POLICY_FILE, "
                                         f"else {DEFAULT_POLICY})")
    parser.add_argument("--prompt", help="the prompt folder, or a name in prompts/ (default CWA_POLICY_PROMPT, "
                                         f"else {DEFAULT_PROMPT})")
    parser.add_argument("--omit", action="append", help="a description claim not shown, e.g. observation; repeat it, or "
                                                         "separate fields with commas (default CWA_POLICY_OMIT, else none)")
    args = parser.parse_args(argv)
    if bool(args.description) == bool(args.dirs) or (args.dirs and len(args.dirs) != 2):
        parser.error("give either <in-dir> <out-dir> or --description FILE")

    if args.description:
        text = sys.stdin.read() if args.description == "-" else Path(args.description).read_text()
        description = json.loads(text)
    else:
        in_dir, out_dir = map(Path, args.dirs)
        try:
            description = json.loads((in_dir / "description.json").read_text())
        except (OSError, ValueError):
            description = None
    try:
        seed = args.seed if args.seed is not None else (env.get("CWA_POLICY_SEED") or None)
        omit = ",".join(args.omit) if args.omit is not None else (env.get("CWA_POLICY_OMIT") or "")
        settings = dict(seed=None if seed is None else int(seed),
                        max_tokens=int(env.get("CWA_POLICY_MAX_TOKENS") or 16384),
                        retry_s=float(env.get("CWA_POLICY_RETRY_S") or 300),
                        prompt=Prompt(args.policy or env.get("CWA_POLICY_FILE") or None,
                                      args.prompt or env.get("CWA_POLICY_PROMPT") or None, omit.split(",")))
    except ValueError as error:  # fail closed, but say why (BadSetting is a ValueError)
        record = {"decision": "deny", "failed_closed": True, "reason": f"bad setting: {error}", "seed": None,
                  "model": None, "queries": 0, "time_taken_s": 0.0, "configuration": None, "trace": None}
    else:
        record = decide(description, model_from_env(env), **settings)
    if args.description:
        print(json.dumps(record, indent=2, ensure_ascii=False))
        return 0
    (out_dir / "decision.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
