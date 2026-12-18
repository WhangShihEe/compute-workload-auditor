#!/usr/bin/env bash
# The policy auditor (auditor/policy/, docs/policy-auditor.md) against a fake
# model: the decision rules, the policy and prompt files and their settings,
# and the default prompt byte for byte. No network, no GPU.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
if out=$(python3 -m unittest discover -s "$repo/auditor/policy" -p 'test_*.py' 2>&1); then
    echo "ok   - policy auditor ($(grep '^Ran ' <<<"$out"))"
else
    echo "$out"
    echo "FAIL - policy auditor"
    exit 1
fi
