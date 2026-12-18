#!/usr/bin/env python3
"""A fake `jl` CLI for the evaluation's tests: lists and pauses machines kept in a JSON file.

    CWA_FAKE_JL_STATE=machines.json fake_jl.py list --json
    CWA_FAKE_JL_STATE=machines.json fake_jl.py pause <machine id> --yes [--json]

The state file is a list of machines in `jl list --json`'s shape (machine_id,
name, status, public_ip, num_gpus). A pause sets the machine's status to
Paused and its public_ip to null. Every call is appended, as its arguments, to
the JSON-lines file CWA_FAKE_JL_LOG if it is set. Standard library only.
"""
import json
import os
import sys
from pathlib import Path


def main(argv):
    state = Path(os.environ["CWA_FAKE_JL_STATE"])
    machines = json.loads(state.read_text())
    if os.environ.get("CWA_FAKE_JL_LOG"):
        with open(os.environ["CWA_FAKE_JL_LOG"], "a") as log:
            log.write(json.dumps(argv) + "\n")
    if argv[:1] == ["list"]:
        print("Some banner text first, as jl may print.")
        print(json.dumps(machines))
    elif argv[:1] == ["pause"] and len(argv) >= 2:
        for machine in machines:
            if str(machine["machine_id"]) == argv[1]:
                machine.update(status="Paused", public_ip=None)
                state.write_text(json.dumps(machines))
                print(json.dumps({"machine_id": machine["machine_id"], "status": "Paused"}))
                return
        print(json.dumps({"error": f"no machine {argv[1]}"}))
        sys.exit(1)
    else:
        print(json.dumps({"error": f"fake jl: unknown command {argv}"}))
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
