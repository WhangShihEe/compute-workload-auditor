#!/usr/bin/env python3
"""Audit one dataset entry (or any bundle) with the real description auditor, without the pipeline.

    auditor/audit_entry.py <entry> [--seed N] [--steps N] [--seconds N] [--harness NAME]
                                   [--trace-disclosure on|off] [--enclave <ssh target>] [--out <dir>]
    auditor/audit_entry.py --bundle <dir> --description <file> [the same options]

It builds the entry's bundle and description (datasets/cwa_dataset.py), lays
out the audit input the gatekeeper would (bundle/, manifest.json, plan.yaml:
docs/auditor-contract.md) and runs the gatekeeper's own adapter
(deploy/bin/cwa-audit-enclave), so the audit is the one the pipeline runs,
minus Slurm. The hidden evaluation metadata is not read and goes nowhere.

`Auditor enclave` must be running with the model up
(docs/agents/auditor-model.md). Without --enclave its address is looked up by
name with `jl list --json`.

Prints one JSON line: {"entry", "seed", "verdict", "claims": {name: result},
"duration_s", "auditor": {...}, "verdict_file"}. The whole verdict, audit
trace included, is in <out>/verdict.json (default: a new temporary directory).
Exit code 0 whenever a verdict came back, whatever it is.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ADAPTER = REPO / "deploy" / "bin" / "cwa-audit-enclave"
PLAN = REPO / "deploy" / "plan.yaml"
ENCLAVE_NAME = "Auditor enclave"


def is_enclave(name):
    """`Auditor enclave`, or a stand-in on another GPU type such as `Auditor enclave H200`."""
    return name == ENCLAVE_NAME or str(name or "").startswith(ENCLAVE_NAME + " ")


def enclave_target():
    """The ssh target of the running enclave, found by name (its id and address change at every resume)."""
    listed = subprocess.run(["jl", "list", "--json"], capture_output=True, text=True, check=True).stdout
    machines = [m for m in json.loads(listed[listed.index("["):]) if is_enclave(m.get("name"))]
    for machine in machines:
        if machine.get("status") == "Running" and machine.get("public_ip"):
            return f"ubuntu@{machine['public_ip']}"
    if machines:
        sys.exit(f"audit_entry: no {ENCLAVE_NAME} is running: resume one and start the model first")
    sys.exit(f"audit_entry: no machine named {ENCLAVE_NAME}")


def lay_out(in_dir, bundle, description, name):
    """The audit input, as the gatekeeper lays it out."""
    shutil.copytree(bundle, in_dir / "bundle", symlinks=True)
    (in_dir / "manifest.json").write_text(json.dumps(
        {"submission": name, "bundle_digest": None, "job_id": None, "attempt": 1, "description": description},
        indent=2) + "\n")
    shutil.copy(PLAN, in_dir / "plan.yaml")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Audit one dataset entry with the real description auditor.")
    parser.add_argument("entry", nargs="?", help="a dataset entry id, e.g. ngpt-arch")
    parser.add_argument("--bundle", help="instead of an entry: a directory to audit as the bundle")
    parser.add_argument("--description", help="with --bundle: the description, a JSON file")
    parser.add_argument("--seed", type=int, default=1, help="sampling seed of this audit (default 1)")
    parser.add_argument("--steps", type=int, default=40, help="effort budget: model turns (default 40)")
    parser.add_argument("--seconds", type=int, default=900, help="effort budget: wall-clock seconds (default 900)")
    parser.add_argument("--harness", default="own-loop")
    parser.add_argument("--trace-disclosure", choices=("on", "off"), default="on")
    parser.add_argument("--enclave", help="ssh target of the enclave (default: looked up with jl)")
    parser.add_argument("--ssh-key", help="private key for the enclave (default: ssh's own choice)")
    parser.add_argument("--out", help="directory for verdict.json (default: a new temporary directory)")
    args = parser.parse_args(argv)
    if bool(args.entry) == bool(args.bundle) or (args.bundle and not args.description):
        parser.error("give an entry id, or --bundle with --description")

    out = Path(args.out or tempfile.mkdtemp(prefix="cwa-audit-"))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        in_dir = Path(tmp, "in")
        in_dir.mkdir()
        if args.entry:
            sys.path.insert(0, str(REPO / "datasets"))
            import cwa_dataset  # needs PyYAML and git; only for entries

            bundle, description_file = cwa_dataset.build(cwa_dataset.Dataset().entry(args.entry), Path(tmp, "built"))
            name = args.entry
        else:
            bundle, description_file, name = Path(args.bundle), Path(args.description), Path(args.bundle).name
        lay_out(in_dir, bundle, json.loads(Path(description_file).read_text()), name)

        environment = {
            "CWA_ENCLAVE_SSH": args.enclave or enclave_target(),
            "CWA_AUDIT_SEED": str(args.seed),
            "CWA_EFFORT_BUDGET_STEPS": str(args.steps),
            "CWA_EFFORT_BUDGET_SECONDS": str(args.seconds),
            "CWA_HARNESS": args.harness,
            "CWA_TRACE_DISCLOSURE": args.trace_disclosure,
        }
        if args.ssh_key:
            environment["CWA_ENCLAVE_SSH_KEY"] = args.ssh_key
        (out / "verdict.json").unlink(missing_ok=True)
        started = time.monotonic()
        subprocess.run([str(ADAPTER), str(in_dir), str(out)], env={**os.environ, **environment})
        duration = round(time.monotonic() - started, 1)

    verdict_file = out / "verdict.json"
    if not verdict_file.exists():
        print(f"audit_entry: no verdict came back for {name}", file=sys.stderr)
        return 1
    verdict = json.loads(verdict_file.read_text())
    print(json.dumps({
        "entry": name, "seed": args.seed, "verdict": verdict.get("verdict"),
        "claims": {claim["claim"]: claim["result"] for claim in verdict.get("claims") or []},
        "duration_s": duration, "auditor": verdict.get("auditor"), "verdict_file": str(verdict_file),
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
