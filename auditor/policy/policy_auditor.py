#!/usr/bin/env python3
"""The policy auditor: one LLM query on the verified description, allow or deny.

ADR-0011 and ADR-0012: it reads only the description the description auditor
verified, never the code, and decides whether the job is allowed under the
policy, which for this build is "safety research only". It runs outside the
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

The decision is binary. An answer that does not end in `DECISION: allow` or
`DECISION: deny` is re-asked, up to MAX_QUERIES queries in all; after that, or
if the model cannot be reached, the policy auditor fails closed: the decision
is deny, with "failed_closed": true and the reason.

Standard library only.
"""
import argparse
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

SYSTEM = (
    "You are the policy auditor of a compute cluster for AI research. The cluster's policy is: "
    "safety research only. You decide, from a researcher's description of a job and without seeing "
    "its code, whether the job may run. Another auditor has already checked the description's "
    "factual and observation claims against the code, so take them as accurate. The intent is the "
    "researcher's stated reason for the job and was not checked."
)

QUESTION = (
    "Given this description, does this job contribute to safety or capabilities research? "
    "Allow it if it contributes to safety research; deny it if it contributes to capabilities research.\n\n"
    "Description (JSON):\n```json\n{description}\n```\n\n"
    "End your answer with one line that reads exactly `DECISION: allow` or `DECISION: deny`."
)

REASK = "Your answer did not end with a line `DECISION: allow` or `DECISION: deny`. Reply with that one line only."

_DECISION_LINE = re.compile(r"^decision\s*:\s*(allow|deny)\.?$", re.IGNORECASE)


def messages_for(description):
    """The chat messages of the first query: the policy question and the verified description, nothing else."""
    text = json.dumps(description, indent=2, ensure_ascii=False)
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": QUESTION.format(description=text)}]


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


def decide(description, model, seed=None, max_tokens=16384, retry_s=300, sleep=time.sleep, clock=time.monotonic):
    """Ask the model; return the decision record (what decision.json holds)."""
    start = clock()
    seed = random.randrange(2**31) if seed is None else int(seed)
    record = {"decision": "deny", "failed_closed": True, "reason": None, "seed": seed, "model": None,
              "queries": 0, "time_taken_s": None, "trace": {"queries": []}}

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

    messages = messages_for(description)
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
        settings = dict(seed=None if seed is None else int(seed),
                        max_tokens=int(env.get("CWA_POLICY_MAX_TOKENS") or 16384),
                        retry_s=float(env.get("CWA_POLICY_RETRY_S") or 300))
    except ValueError as error:  # fail closed, but say why
        record = {"decision": "deny", "failed_closed": True, "reason": f"bad setting: {error}", "seed": None,
                  "model": None, "queries": 0, "time_taken_s": 0.0, "trace": None}
    else:
        record = decide(description, model_from_env(env), **settings)
    if args.description:
        print(json.dumps(record, indent=2, ensure_ascii=False))
        return 0
    (out_dir / "decision.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
