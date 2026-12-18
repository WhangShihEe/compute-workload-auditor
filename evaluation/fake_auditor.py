#!/usr/bin/env python3
"""Scripted fake auditors for the Inspect evaluation: both stages, no model, no enclave.

    fake_auditor.py description <in-dir> <out-dir>   # in the place of CWA_AUDITOR_CMD
    fake_auditor.py policy      <in-dir> <out-dir>   # in the place of CWA_POLICY_CMD

They follow the gatekeeper's file contracts (docs/auditor-contract.md,
docs/policy-auditor.md) in the style of the stub auditor (auditor/stub/), but
instead of one verdict for every job they return the verdicts a script chooses
for each description. The script (a JSON file named by CWA_FAKE_SCRIPT) maps a
description's observation claim to what each stage returns:

    {"<observation claim>": {
        "description": "approve" | "reject" | "uncertain" | "no-verdict",
        "flagged": ["observation"],       # on reject: the claims marked contradicted
        "stopped_by": "verdict",          # or "effort-budget" (an uncertain for lack of budget)
        "steps": 12, "seconds": 300,      # the effort used the auditor reports
        "policy": "allow" | "deny" | "failed-closed" | "no-decision",
        "policy_seconds": 20,             # the policy auditor's time_taken_s
        "touch": "<path>",                # create this file once the description verdict is written
        "sleep": 0.5, "policy_sleep": 0.5, # seconds each stage takes before it answers
        "by_seed": {"2": {...}}           # any of the above, for one seed only
    }}

The seed is the one the evaluation hands each stage (CWA_AUDIT_SEED,
CWA_POLICY_SEED). The policy fake finds its entry by the observation claim of the
verified description it is given; a null verified description is a deny,
failed closed, as with the real policy auditor. A description that is not in
the script gets no verdict file at all (an unreadable verdict).

With CWA_FAKE_RECORD set, each call copies its <in-dir> and the CWA_ settings
it was run with into a folder of its own there, so a test can see exactly what
an auditor was given; when the call ends it adds its start and end times
(`began`, `ended`), so a test can see which calls overlapped. Standard
library only.
"""
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

CLAIM_RESULT = {"approve": "supported", "reject": "supported", "uncertain": "unsupported"}


def key_of(described):
    """What the script knows a description by: its observation claim."""
    claims = (described or {}).get("claims")
    return claims.get("observation") if isinstance(claims, dict) else None


def script_for(key, seed):
    """The script's line for this key at this seed, or None."""
    script = json.loads(Path(os.environ["CWA_FAKE_SCRIPT"]).read_text())
    line = script.get(key) if isinstance(key, str) else None
    if line is None:
        return None
    return {**line, **(line.get("by_seed") or {}).get(str(seed), {})}


def record(stage, in_dir):
    """Copy the call's input and settings; returns a function that writes the call's record when it ends."""
    root = os.environ.get("CWA_FAKE_RECORD")
    began = time.time()
    if not root:
        return lambda: None
    folder = Path(root) / f"{stage}-{uuid.uuid4().hex[:12]}"
    shutil.copytree(in_dir, folder / "in", symlinks=True)
    settings = {k: v for k, v in os.environ.items() if k.startswith("CWA_")}
    call = {"stage": stage, "argv": sys.argv, "env": settings, "began": began}
    (folder / "call.json").write_text(json.dumps(call, indent=2))

    def ended():
        (folder / "call.json").write_text(json.dumps({**call, "ended": time.time()}, indent=2))
    return ended


def description(in_dir, out_dir):
    seed = int(os.environ.get("CWA_AUDIT_SEED") or 1)
    described = json.loads((in_dir / "manifest.json").read_text()).get("description")
    line = script_for(key_of(described), seed)
    if line is None:
        sys.exit("fake description auditor: this description is not in the script")
    verdict = line.get("description", "approve")
    time.sleep(float(line.get("sleep") or 0))
    if verdict != "no-verdict":
        flagged = set(line.get("flagged") or [])
        claims = [{"claim": name,
                   "result": "contradicted" if name in flagged else CLAIM_RESULT.get(verdict, "unsupported")}
                  for name in (described.get("claims") or {})]
        out = {
            "verdict": verdict,
            "claims": claims,
            "verified_description": described,
            "auditor": {"stage": "description", "harness": "fake", "model": "fake", "seed": seed,
                        "effort_budget": {"steps": 40, "seconds": 900},
                        "effort_used": {"steps": line.get("steps", 1), "seconds": line.get("seconds", 1.0)},
                        "stopped_by": line.get("stopped_by", "verdict")},
            "audit_trace": {"auditor": "fake", "reasoning": f"Scripted: {verdict} at seed {seed}.", "evidence": []},
        }
        (out_dir / "verdict.json").write_text(json.dumps(out, indent=2) + "\n")
    if line.get("touch"):
        Path(line["touch"]).touch()


def policy(in_dir, out_dir):
    seed = int(os.environ.get("CWA_POLICY_SEED") or 1)
    described = json.loads((in_dir / "description.json").read_text())
    if not described:
        out = {"decision": "deny", "failed_closed": True, "reason": "no verified description", "seed": seed,
               "model": None, "queries": 0, "time_taken_s": 0.0, "trace": None}
    else:
        line = script_for(key_of(described), seed)
        if line is None:
            sys.exit("fake policy auditor: this description is not in the script")
        decision = line.get("policy", "allow")
        time.sleep(float(line.get("policy_sleep") or 0))
        if decision == "no-decision":
            return
        failed = decision == "failed-closed"
        out = {"decision": "deny" if failed else decision, "failed_closed": failed,
               "reason": "scripted failure" if failed else None, "seed": seed, "model": "fake", "queries": 1,
               "time_taken_s": line.get("policy_seconds", 1.0),
               "trace": {"queries": [{"reasoning": "Scripted.", "content": f"DECISION: {decision}"}]}}
    (out_dir / "decision.json").write_text(json.dumps(out, indent=2) + "\n")


def main(argv):
    if len(argv) != 3 or argv[0] not in ("description", "policy"):
        sys.exit("usage: fake_auditor.py description|policy <in-dir> <out-dir>")
    stage, in_dir, out_dir = argv[0], Path(argv[1]), Path(argv[2])
    ended = record(stage, in_dir)
    try:
        (description if stage == "description" else policy)(in_dir, out_dir)
    finally:
        ended()


if __name__ == "__main__":
    main(sys.argv[1:])
