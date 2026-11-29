#!/usr/bin/env python3
"""The stub description auditor.

It follows the file contract of the real one (ADR-0005, docs/auditor-contract.md):
it reads /in (bundle/, manifest.json, plan.yaml) and writes only /out/verdict.json.
It checks nothing. Its decision is the STUB_VERDICT setting, every claim in the
submitted description gets the matching result, and the description is passed
through unchanged as the verified description (ADR-0012). The audit trace is
kept apart from the verdict and left out when TRACE_DISCLOSURE is off (ADR-0014).

It knows nothing about Slurm. Standard library only.
"""
import json
import os
import sys
from pathlib import Path

# What the stub says about each claim, so the per-claim results agree with the decision.
CLAIM_RESULT = {"approve": "supported", "reject": "contradicted", "uncertain": "unsupported"}


def claim_names(description):
    """The names of the claims in a description, if it has the usual shape."""
    claims = description.get("claims") if isinstance(description, dict) else None
    return list(claims) if isinstance(claims, dict) else []


def first_line(path):
    with open(path, errors="replace") as f:
        return f.readline().rstrip("\n")


def audit(in_dir, decision, disclose):
    """Return the contents of verdict.json for the audit in in_dir."""
    manifest = json.loads((in_dir / "manifest.json").read_text())
    description = manifest.get("description")
    names = claim_names(description)
    files = sorted(str(p.relative_to(in_dir / "bundle")) for p in (in_dir / "bundle").rglob("*") if p.is_file())

    trace = None
    if disclose:
        # Shaped like real evidence (a file, a line, a quote) so that whatever
        # displays a trace has something to show. The quote is why a trace is
        # confidential: it repeats the bundle's code.
        evidence = [
            {"claim": name, "file": file, "line": 1, "quote": first_line(in_dir / "bundle" / file)}
            for name, file in zip(names, files * len(names))
        ]
        trace = {
            "auditor": "stub",
            "reasoning": (
                f"Stub auditor: nothing was checked. The decision '{decision}' is the STUB_VERDICT setting. "
                f"The bundle has {len(files)} file(s)."
            ),
            "evidence": evidence,
        }
    return {
        "verdict": decision,
        "claims": [{"claim": name, "result": CLAIM_RESULT[decision]} for name in names],
        "verified_description": description,
        "audit_trace": trace,
    }


def main():
    in_dir = Path(os.environ.get("AUDIT_IN_DIR", "/in"))
    out_dir = Path(os.environ.get("AUDIT_OUT_DIR", "/out"))
    decision = os.environ.get("STUB_VERDICT", "approve")
    if decision not in CLAIM_RESULT:
        sys.exit(f"stub auditor: STUB_VERDICT must be approve, reject or uncertain, not {decision!r}")
    disclose = os.environ.get("TRACE_DISCLOSURE", "on").lower() not in ("off", "0", "false", "no")
    result = audit(in_dir, decision, disclose)
    (out_dir / "verdict.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
