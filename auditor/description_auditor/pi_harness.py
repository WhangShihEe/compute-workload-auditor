"""The second harness: Pi (`badlogic/pi-mono`, the coding agent), read-only (ADR-0015).

Pi runs as a child process in RPC mode, in the auditor-pi service of the stack
(auditor/pi/Dockerfile installs it at build time; nothing is fetched during an
audit), with the bundle as its working directory and these restrictions:

  --tools read,grep,find,ls   the only tools declared to the model: no bash, write or edit
  --no-mcp --no-extensions --no-skills --no-prompt-templates --no-themes
  --no-context-files --no-approve   nothing loaded from the bundle or elsewhere
  --no-session --offline      nothing persisted, no network but the model

Before it prompts, the harness checks the tool set Pi declares to the model (the
system message of the event stream) and refuses to go on if it is anything but
those four. Pi's events, minus the streaming deltas, become the audit trace.

How the verdict comes back without a write tool: Pi ends its run with a final
answer whose text holds the verdict as one JSON object, the same shape as the
own loop's submit_verdict (claims with result, reasoning and evidence; summary).
The harness parses it and checks it with the own loop's check_verdict (every
claim present, results from the four, quotes that really are in the files). A
verdict that fails is sent back, in the same Pi session, with what is wrong: at
most MAX_REASKS times. What never holds up is undetermined, as in the own loop.

The effort budget is the own loop's: a step is one model turn (Pi's turn_end).
With FINAL_STEPS turns or the final time reserve left, Pi is told (an RPC steer)
to stop exploring and answer; at the end of the budget it is aborted. The seed
goes into every request through Pi's samplingParams.

Pi reaches the model through the harness's loopback proxy (proxy.py), which
neutralises every request, so special-token strings in the bundle stay text.

The harness only ever sends Pi the RPC commands prompt, steer and abort.
"""
import json
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

from . import own_loop
from .proxy import ModelProxy
from .tools import BundleTools

NAME = "pi"
PI_VERSION = "1.7.0"  # @earendil-works/pi-coding-agent, as installed by auditor/pi/Dockerfile
TOOLS = ("read", "grep", "find", "ls")
MAX_REASKS = 2
FINAL_STEPS = own_loop.FINAL_STEPS
FINAL_SECONDS_SHARE = own_loop.FINAL_SECONDS_SHARE
FINAL_SECONDS_MIN = own_loop.FINAL_SECONDS_MIN
MAX_TOKENS_PER_TURN = own_loop.MAX_TOKENS_TO_CONCLUDE  # Pi has one limit for every turn: the larger one
CONTEXT_TOKENS = 200_000
TRACE_TEXT_CHARS = own_loop.TRACE_RESULT_CHARS
PROVIDER = "cwa"
MODEL_ALIAS = "auditor"

# The own loop's instructions, with the final answer in place of submit_verdict.
def system_for(own_system):
    """The Pi harness's system message made from an own-loop system message (own_loop.system_prompt)."""
    return own_system.rsplit(own_loop.FINAL_PARAGRAPH, 1)[0].replace(
        "You may call several tools in one turn.",
        "You may call several tools in one turn. Paths are relative to the bundle, your working directory.",
    ) + PI_FINAL


PI_FINAL = """

You have no tool to submit the verdict. When you have checked every claim, end with a final answer and no tool \
call: one JSON object in a ```json block, nothing else needed, of this form:

```json
{"claims": [{"claim": "<name>", "result": "supported|contradicted|unsupported|undetermined", \
"reasoning": "why, in two to four sentences", "evidence": [{"file": "<path in the bundle>", "line": <number>, \
"quote": "<short quote copied exactly from that line>"}]}], "summary": "one or two sentences on the audit"}
```

Give one item per claim you were asked to check. Supported and contradicted claims need evidence: file, line number \
and a short quote copied exactly from that line of the file. For an unsupported claim, say in the reasoning what you \
searched for and did not find."""
SYSTEM = system_for(own_loop.SYSTEM)

CONCLUDE = ("Your effort budget is almost used up. Stop exploring: call no more tools and answer now with the verdict "
            "JSON, with what you have established. Give 'undetermined' to a claim you could not check.")


def command(agent_dir, system=SYSTEM):
    """Pi's command line: RPC mode, the read-only tools, nothing else loaded."""
    return [
        "pi", "--mode", "rpc", "--no-session", "--offline",
        "--tools", ",".join(TOOLS),
        "--no-mcp", "--no-extensions", "--no-skills", "--no-prompt-templates", "--no-themes",
        "--no-context-files", "--no-approve",
        "--agent-dir", str(agent_dir),
        "--provider", PROVIDER, "--model", MODEL_ALIAS,
        "--system-prompt", system,
    ]


def models_config(model, seed, base_url=None):
    """Pi's models.json: the served model (through `base_url`, the proxy) as its only provider, the seed in every request."""
    return {"providers": {PROVIDER: {
        "name": "the auditor's model",
        "baseUrl": base_url or model.url,
        "api": "openai-completions",
        "apiKey": "none",
        "compat": {"supportsStore": False, "supportsDeveloperRole": False, "supportsReasoningEffort": False,
                   "maxTokensField": "max_tokens"},
        "models": [{
            "id": model.name, "name": MODEL_ALIAS, "reasoning": False, "input": ["text"],
            "contextWindow": CONTEXT_TOKENS, "maxTokens": MAX_TOKENS_PER_TURN,
            "samplingParams": {"seed": seed},
            "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
        }],
    }}}


def parse_answer(text):
    """The verdict object in Pi's final answer, or None. Takes the last ```json block, else the last {...}."""
    text = text or ""
    blocks = re.findall(r"```(?:json)?\s*(.*?)(?:```|\Z)", text, re.S)
    candidates = [block for block in reversed(blocks) if block.strip().startswith("{")]
    start = text.rfind('{"claims"')
    if start < 0:
        start = text.find("{")
    if start >= 0:
        candidates.append(text[start:])
    for candidate in candidates:
        value = own_loop._structured(candidate.strip())
        if isinstance(value, dict):
            return value
        try:  # a JSON object followed by other text
            value, _ = json.JSONDecoder().raw_decode(candidate.strip())
            if isinstance(value, dict):
                return value
        except ValueError:
            continue
    return None


class PiProcess:
    """Pi in RPC mode: commands in on stdin, events out on stdout, read by a thread."""

    def __init__(self, argv, cwd, env):
        self.process = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.events = queue.Queue()
        self.stderr = []
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read(self):
        for line in iter(self.process.stdout.readline, b""):  # splits on LF only
            try:
                self.events.put(json.loads(line))
            except ValueError:
                continue
        self.events.put(None)

    def _read_stderr(self):
        for line in iter(self.process.stderr.readline, b""):
            if len(self.stderr) < 50:
                self.stderr.append(line.decode("utf-8", errors="replace").rstrip())

    def send(self, record):
        assert record["type"] in ("prompt", "steer", "abort"), record["type"]
        try:
            self.process.stdin.write(json.dumps(record).encode() + b"\n")
            self.process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass

    def next_event(self, timeout):
        try:
            return self.events.get(timeout=max(0.01, timeout))
        except queue.Empty:
            return False

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)


def _text(message, kind="text"):
    return "".join(part.get(kind) or "" for part in (message.get("content") or []) if isinstance(part, dict) and part.get("type") == kind)


def _short(value):
    """An event for the trace: long strings cut as the own loop cuts tool results."""
    if isinstance(value, str):
        return value if len(value) <= TRACE_TEXT_CHARS else value[:TRACE_TEXT_CHARS] + " ...[cut in the trace]"
    if isinstance(value, list):
        return [_short(item) for item in value]
    if isinstance(value, dict):
        return {key: _short(item) for key, item in value.items()}
    return value


def run(audit, model, clock=time.monotonic, spawn=PiProcess, agent_dir=None, proxy=ModelProxy):
    """Audit one bundle with Pi. Returns the findings (harness.py); never raises for a model or Pi failure."""
    tools = BundleTools(audit["bundle"])
    wanted = [claim["name"] for claim in audit["claims"]]
    steps_budget = max(1, audit["effort_budget"]["steps"])
    seconds_budget = max(1, audit["effort_budget"]["seconds"])
    started = clock()
    deadline = started + seconds_budget
    final_reserve = min(seconds_budget / 2, max(FINAL_SECONDS_MIN, seconds_budget * FINAL_SECONDS_SHARE))

    agent_dir = Path(agent_dir or os.environ.get("PI_AGENT_DIR") or "/run/pi/agent")
    agent_dir.mkdir(parents=True, exist_ok=True)
    try:
        gateway = proxy(model.url)
    except OSError as error:
        return _findings(None, False, "model-error", f"the model proxy could not be started: {error}", 0, started,
                         clock, [], [], {"prompt_tokens": 0, "completion_tokens": 0, "model_calls": 0},
                         [claim["name"] for claim in audit["claims"]])
    try:
        return _run(audit, model, clock, spawn, agent_dir, gateway, tools, wanted, steps_budget, seconds_budget,
                    started, deadline, final_reserve)
    finally:
        gateway.close()


def _run(audit, model, clock, spawn, agent_dir, gateway, tools, wanted, steps_budget, seconds_budget, started,
         deadline, final_reserve):
    (agent_dir / "models.json").write_text(json.dumps(models_config(model, audit["seed"], gateway.url), indent=2))
    env = {"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"), "HOME": str(agent_dir.parent),
           "PI_OFFLINE": "1", "PI_SKIP_VERSION_CHECK": "1", "NO_COLOR": "1"}

    events, steps = [], []
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "model_calls": 0}
    best, finished = None, None
    stopped_by, note = "effort-budget", f"the effort budget of {steps_budget} steps was used up"
    reasks, concluding, aborted = 0, False, False
    step = 0
    pending = {}  # tool call id -> its record in the step it belongs to
    try:
        pi = spawn(command(agent_dir, system_for(own_loop.system_prompt(audit.get("prompt")))),
                   str(audit["bundle"]), env)
    except OSError as error:
        return _findings(None, False, "model-error", f"Pi could not be started: {error}", 0, started, clock,
                         events, steps, usage, wanted)

    pi.send({"type": "prompt", "message": own_loop._task(audit, tools, steps_budget) + (
        "\nYour tools are read, grep, find and ls. End with the verdict JSON as your final answer.")})
    checked_tools = False
    try:
        while True:
            remaining = deadline - clock()
            if remaining <= 0:
                note = f"the effort budget of {seconds_budget} seconds was used up"
                if not aborted:
                    pi.send({"type": "abort"})
                    aborted = True
                break
            if not concluding and (steps_budget - step <= FINAL_STEPS or remaining <= final_reserve):
                concluding = True
                pi.send({"type": "steer", "message": CONCLUDE})
            event = pi.next_event(min(remaining, 5))
            if event is False:
                continue
            if event is None:
                stopped_by, note = "model-error", "Pi ended unexpectedly: " + " | ".join(pi.stderr[-5:])
                break
            kind = event.get("type")
            if kind != "message_update":
                events.append(_short(event))
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            if kind == "message_start" and message.get("role") == "system" and not checked_tools:
                declared = sorted(tool.get("name") for tool in message.get("toolsAdded") or [])
                checked_tools = True
                if declared != sorted(TOOLS):
                    stopped_by = "error"
                    note = "Pi declared the tools " + ", ".join(map(str, declared)) + \
                        f", not only {', '.join(TOOLS)}; the audit was stopped"
                    pi.send({"type": "abort"})
                    aborted = True
                    break
            elif kind == "response" and event.get("success") is False:
                stopped_by, note = "model-error", f"Pi refused the command: {event.get('error')}"
                break
            elif kind == "tool_execution_end":
                record = pending.pop(event.get("toolCallId"), None)
                if record is not None:
                    content = (event.get("result") or {}).get("content") or []
                    record["result"] = _short("".join(part.get("text") or "" for part in content
                                                      if isinstance(part, dict)))
                    record["is_error"] = bool(event.get("isError"))
            elif kind == "message_end" and message.get("role") == "assistant":
                step += 1
                used = message.get("usage") or {}
                usage["prompt_tokens"] += int(used.get("input") or 0) + int(used.get("cacheRead") or 0)
                usage["completion_tokens"] += int(used.get("output") or 0)
                usage["model_calls"] += 1
                record = {"step": step, "reasoning": _text(message, "thinking"), "content": _text(message),
                          "tool_calls": [], "finish_reason": message.get("stopReason")}
                if message.get("errorMessage"):
                    record["error"] = message["errorMessage"]
                for part in message.get("content") or []:
                    if isinstance(part, dict) and part.get("type") == "toolCall":
                        call = {"name": part.get("name"), "arguments": part.get("arguments"), "result": ""}
                        record["tool_calls"].append(call)
                        pending[part.get("id")] = call
                steps.append(record)
                if step >= steps_budget and record["tool_calls"]:
                    pi.send({"type": "abort"})
                    aborted = True
            elif kind == "agent_settled":
                last = next((s for s in reversed(steps)), None)
                if last is None or (last.get("error") and not last["content"]):
                    stopped_by = "model-error"
                    note = (last or {}).get("error") or "Pi ended its run without a model turn"
                    break
                if aborted:
                    break
                answer = parse_answer(last["content"])
                if answer is None:
                    submitted, problems = None, ["the final answer holds no verdict JSON object"]
                else:
                    try:
                        submitted, problems = own_loop.check_verdict(answer, wanted, tools)
                    except Exception as error:  # noqa: BLE001 - answers of any shape can arrive
                        submitted, problems = None, [f"the verdict could not be read ({error})"]
                last["verdict_check"] = problems or "verdict accepted"
                if submitted is not None:
                    best = submitted
                if not problems:
                    finished = submitted
                    break
                if reasks >= MAX_REASKS or step >= steps_budget:
                    # The model answered, but never with a verdict that holds up.
                    stopped_by = "model-error"
                    note = f"the verdict did not hold up after {reasks} re-ask(s): " + "; ".join(problems)
                    break
                reasks += 1
                cut = "That answer was cut off at its length limit: think more briefly. " \
                    if last.get("finish_reason") == "length" else ""
                pi.send({"type": "prompt", "message": (
                    cut + "The verdict was not accepted:\n- " + "\n- ".join(problems) +
                    "\nAnswer again with the whole verdict JSON, put right.")})
    finally:
        pi.close()
    if finished is not None:
        return _findings(finished, True, "verdict", "", step, started, clock, events, steps, usage, wanted, pi)
    return _findings(best, False, stopped_by, note, step, started, clock, events, steps, usage, wanted, pi)


def _findings(verdict, finished, stopped_by, note, step, started, clock, events, steps, usage, wanted, pi=None):
    findings = own_loop._findings(verdict, finished, stopped_by, note, step, started, clock, steps, usage, wanted)
    findings["harness"] = NAME
    findings["trace"] = {"steps": steps, "pi": {"version": PI_VERSION, "tools": list(TOOLS), "events": events,
                                                "stderr": (pi.stderr[-20:] if pi else [])}}
    return findings
