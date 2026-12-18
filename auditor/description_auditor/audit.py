"""The description auditor: one audit through the file contract (ADR-0005).

Reads /in (bundle/, manifest.json, plan.yaml), runs the harness named by the
HARNESS setting on the claims the audit plan says to check against the code,
and writes /out/verdict.json: the verdict, and apart from it the audit trace
(ADR-0014). It knows nothing about Slurm, executes nothing from the bundle and
writes nothing else. Whatever goes wrong, a verdict is written: uncertain.
An uncertain verdict is in place before the audit starts, and the process ends
itself a minute after the time budget, so that holds even if the audit hangs.

Settings (environment):
  MODEL_URL               the model's OpenAI-compatible endpoint (default http://vllm:8000/v1)
  MODEL_NAME              the name requests put in "model" (default auditor)
  MODEL_ID, MODEL_REVISION  what the stack is set to serve. The verdict records what the endpoint
                          itself says it serves, and this revision only if the two agree
  HARNESS                 own-loop (default); see harness.py
  AUDIT_SEED              the sampling seed of this audit (default 1)
  EFFORT_BUDGET_STEPS     effort budget: model turns (default 40)
  EFFORT_BUDGET_SECONDS   effort budget: wall-clock seconds (default 900)
  TRACE_DISCLOSURE        on (default) or off: off leaves the audit trace out
  AUDITOR_PROMPT          the prompt: default (the own loop's SYSTEM), or the name of a variant in
                          prompts/ (prompts/<name>.md). Recorded in the verdict when not the default
  AUDIT_IN_DIR, AUDIT_OUT_DIR  /in and /out, for running outside the stack

Standard library only.
"""
import json
import os
import signal
import time
import traceback
from pathlib import Path

from . import harness as harnesses
from . import own_loop
from .model import ChatModel

# Results the harness gives a checked claim, plus the two the assembly adds.
NOT_CHECKED = "not_checked"  # the plan says the claim is not checked against the code
MISSING = "missing"          # the plan requires the claim and the description lacks it
FAILING = ("contradicted", "unsupported", MISSING)


def load_plan(path):
    """The audit plan: YAML in its JSON subset, comment lines starting with '#'. {} if unreadable."""
    try:
        text = "\n".join(line for line in Path(path).read_text().splitlines() if not line.lstrip().startswith("#"))
        plan = json.loads(text)
    except (OSError, ValueError):
        return {}
    return plan if isinstance(plan, dict) else {}


def plan_claims(plan):
    claims = plan.get("claims")
    return [c for c in claims if isinstance(c, dict) and isinstance(c.get("name"), str)] if isinstance(claims, list) else []


def decide(results):
    """The verdict that follows from the results of the claims.

    reject: a claim is contradicted, unsupported or missing. uncertain: none
    is, but one could not be determined. approve: every checked claim is
    supported.
    """
    if any(result in FAILING for result in results):
        return "reject"
    if all(result in ("supported", NOT_CHECKED) for result in results) and "supported" in results:
        return "approve"
    return "uncertain"


def settings_from(environ):
    def number(name, default):
        try:
            return int(environ.get(name) or default)
        except ValueError:
            return default

    return {
        "model_url": environ.get("MODEL_URL") or "http://vllm:8000/v1",
        "model_name": environ.get("MODEL_NAME") or "auditor",
        "model_id": environ.get("MODEL_ID") or environ.get("MODEL_NAME") or "auditor",
        "model_revision": environ.get("MODEL_REVISION") or None,
        "harness": environ.get("HARNESS") or harnesses.DEFAULT,
        "seed": number("AUDIT_SEED", 1),
        "effort_budget": {"steps": number("EFFORT_BUDGET_STEPS", 40), "seconds": number("EFFORT_BUDGET_SECONDS", 900)},
        "disclose": environ.get("TRACE_DISCLOSURE", "on") != "off",
        "prompt": environ.get("AUDITOR_PROMPT") or None,
    }


def _bad_prompt(name):
    """Why prompt `name` cannot be used, or None."""
    try:
        own_loop.system_prompt(name)
    except own_loop.BadPrompt as error:
        return str(error)
    return None


# After the time budget, how long the process may still take to write its verdict.
HARD_LIMIT_GRACE_SECONDS = 60  # AUDIT_HARD_LIMIT_GRACE_SECONDS overrides it (for tests)


def audit(in_dir, settings, model=None, clock=time.monotonic, unfinished=False):
    """Return the contents of verdict.json for the audit in in_dir. Never raises.

    With unfinished=True nothing is audited: the result is the verdict of an
    audit that was stopped before it could give one.
    """
    started = clock()
    description, claims, findings, problem, failed = None, [], None, None, False
    served = None
    try:
        manifest = json.loads((Path(in_dir) / "manifest.json").read_text())
        description = manifest.get("description") if isinstance(manifest, dict) else None
        claims = plan_claims(load_plan(Path(in_dir) / "plan.yaml"))
        described = description.get("claims") if isinstance(description, dict) else None
        described = described if isinstance(described, dict) else {}
        to_check = [c for c in claims if c.get("check") == "code"]
        missing = [c["name"] for c in to_check if not str(described.get(c["name"]) or "").strip()]
        run = harnesses.HARNESSES.get(settings["harness"])
        if unfinished:
            problem = "the audit was stopped at its hard limit before it gave a verdict"
        elif not to_check:
            problem = "the audit plan names no claim to check against the code"
        elif missing:
            problem = "the description lacks the required claim(s) " + ", ".join(missing) + "; nothing was audited"
        elif settings.get("prompt") and settings["prompt"] != own_loop.DEFAULT_PROMPT and _bad_prompt(settings["prompt"]):
            problem = _bad_prompt(settings["prompt"])
        elif run is None:
            problem = f"there is no harness '{settings['harness']}' (harnesses: {', '.join(harnesses.HARNESSES)})"
        else:
            model = model or ChatModel(settings["model_url"], settings["model_name"])
            served = model.served_model() if hasattr(model, "served_model") else None
            findings = run({
                "bundle": Path(in_dir) / "bundle",
                "description": description,
                "claims": to_check,
                "context_claims": [c for c in claims if c.get("check") != "code"],
                "seed": settings["seed"],
                "effort_budget": settings["effort_budget"],
                "prompt": settings.get("prompt"),
            }, model)
    except Exception:  # noqa: BLE001 - whatever happens, the audit ends with a verdict
        problem = "the audit failed: " + traceback.format_exc(limit=3)
        findings, failed = None, True

    found = (findings or {}).get("claims") or {}
    described = description.get("claims") if isinstance(description, dict) else None
    described = described if isinstance(described, dict) else {}
    results = []
    for claim in claims:
        name = claim["name"]
        if claim.get("check") != "code":
            result = NOT_CHECKED
        elif not str(described.get(name) or "").strip():
            result = MISSING
        else:
            result = (found.get(name) or {}).get("result") or "undetermined"
        results.append({"claim": name, "result": result})
    verdict = decide([r["result"] for r in results]) if results else "uncertain"

    stopped_by = (findings or {}).get("stopped_by") or (
        "error" if failed else "hard-limit" if unfinished else "not-audited")
    auditor = {
        "stage": "description",
        "harness": settings["harness"],
        # What answered, as the endpoint names it; the settings' word where it did not say.
        "model": served or settings["model_id"],
        "model_revision": settings["model_revision"] if served in (None, settings["model_id"]) else None,
        "seed": settings["seed"],
        "effort_budget": settings["effort_budget"],
        "effort_used": {
            "steps": (findings or {}).get("steps", 0),
            "seconds": (findings or {}).get("seconds", round(clock() - started, 1)),
        },
        "stopped_by": stopped_by,
        "trace_disclosure": "on" if settings["disclose"] else "off",
    }
    if settings.get("prompt") and settings["prompt"] != own_loop.DEFAULT_PROMPT and not _bad_prompt(settings["prompt"]):
        auditor["prompt"] = own_loop.prompt_record(settings["prompt"])
    trace = None
    if settings["disclose"]:
        note = problem or (findings or {}).get("note") or ""
        summary = (findings or {}).get("summary") or ""
        trace = {
            "auditor": "description",
            "harness": settings["harness"],
            "model": auditor["model"],
            "seed": settings["seed"],
            "reasoning": " ".join(part for part in (summary, note) if part),
            "claims": [
                {"claim": r["claim"], "result": r["result"], "reasoning": (found.get(r["claim"]) or {}).get("reasoning", "")}
                for r in results
            ],
            "evidence": [
                {"claim": name, **evidence}
                for name, claim in found.items() for evidence in claim.get("evidence") or []
            ],
            "usage": (findings or {}).get("usage") or {},
            **((findings or {}).get("trace") or {}),
        }
    return {
        "verdict": verdict,
        "claims": results,
        "verified_description": description,
        "auditor": auditor,
        "audit_trace": trace,
    }


def main():
    in_dir = Path(os.environ.get("AUDIT_IN_DIR") or "/in")
    out_dir = Path(os.environ.get("AUDIT_OUT_DIR") or "/out")
    settings = settings_from(os.environ)

    def write(verdict):
        (out_dir / "verdict.json").write_text(json.dumps(verdict, indent=2) + "\n")

    # The verdict of an audit that never finished, in place first. Then a hard limit the
    # audit cannot outlast: the alarm has no handler, so it ends the process outright,
    # even inside a regular-expression search that would not return.
    write(audit(in_dir, settings, unfinished=True))
    try:
        grace = int(os.environ.get("AUDIT_HARD_LIMIT_GRACE_SECONDS") or HARD_LIMIT_GRACE_SECONDS)
    except ValueError:
        grace = HARD_LIMIT_GRACE_SECONDS
    signal.alarm(max(1, settings["effort_budget"]["seconds"] + grace))
    verdict = audit(in_dir, settings)
    signal.alarm(0)
    write(verdict)


if __name__ == "__main__":
    main()
