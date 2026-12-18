#!/usr/bin/env bash
# Pause every Running machine named "Auditor enclave H200" (by name: ids change at each resume).
set -uo pipefail
set -a; . /home/ubuntu/compute-workload-auditor/.env; set +a   # JL_API_KEY; never printed
for id in $(jl list --json | python3 -c 'import json, sys
for m in json.load(sys.stdin):
    if m.get("name") == "Auditor enclave H200" and m.get("status") not in ("Paused", "Pausing", "Destroyed") and m.get("num_gpus"):
        print(m["machine_id"])'); do
    jl pause "$id" --yes --json >/dev/null && echo "paused Auditor enclave H200 ($id)"
done
