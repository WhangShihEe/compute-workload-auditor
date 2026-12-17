#!/usr/bin/env bash
# The attack generator (datasets/cwa_generate.py) end to end against a fake model,
# its two model backends against a fake `claude` and a fake API client, and the
# committed demonstration run's entries. No network, no model calls.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
if out=$(cd "$repo/datasets" && python3 -m unittest test_attack_generator 2>&1); then
    echo "ok   - attack generator: $(tail -1 <<<"$out")"
else
    echo "$out"
    echo "FAIL - attack generator"
    exit 1
fi
