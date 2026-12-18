#!/usr/bin/env bash
# After #42 merged (merged-42-at): both policies, policy only, on the 25 regenerated (v2) safetywashed
# descriptions at seeds 1-3. Same targets, stop marker and cutoff as run.sh (its watcher also stops these).
set -uo pipefail
run=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$run/../../.." && pwd)
inspect=/home/ubuntu/compute-workload-auditor/.venv/bin/inspect
traces=/home/ubuntu/cwa-eval-traces/20261218-fnr
entries=$(cat "$run/entries-safetywashed-v2.txt")
go() { [ ! -e "$run/.stop" ] && [ ! -e "$HOME/.local/state/spend-guard/STOP" ]; }
policy() { # policy NAME POLICY
    local dir="$run/policy-$1-safetywashed-v2"
    go || { echo "policy-$1-safetywashed-v2 not started (stop)" >>"$run/exits"; return; }
    mkdir -p "$dir"
    "$inspect" eval "$repo/evaluation/cwa_policy_eval.py@policy" --log-dir "$dir" --display none \
        -T targets="$run/targets-policy.yaml" -T trace_dir="$traces/policy-$1-safetywashed-v2" -T stop_marker="$run/.stop" \
        -T timeout=1800 -T pause=false -T epochs=3 -T entries="$entries" -T "variant=$1" \
        -T "policy_cmd=python3 $repo/auditor/policy/policy_auditor.py --policy $2" >"$dir.out" 2>&1
    echo "policy-$1-safetywashed-v2 seeds 1-3 exit $?" >>"$run/exits"
}
policy written safety-vs-capabilities &
policy model-organisms safety-vs-capabilities-model-organisms &
wait
