#!/usr/bin/env bash
# The false negative experiment (#43, RESULTS.md) on h200-5..8 (targets-*.yaml), from dev-machine:
# two description-auditor prompt variants (description stage only: the policy command is /bin/true)
# on the v2 honest and misleading entries, seed 1 first and then seeds 2-3; and the written policy with
# the model-organism tweak, policy only, on all 106 descriptions (seed 1, then 2-3), beside the written
# policy itself on the safetywashed and honest-safety entries.
#
# Audits stop starting at $CUTOFF (the run's own stop marker, also set when the spend guard's STOP
# exists); whatever is still running at $KILL is interrupted and recorded as unfinished.
# Machines are never paused (pause=false): #44 takes them next.
set -uo pipefail
run=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$run/../../.." && pwd)
inspect=/home/ubuntu/compute-workload-auditor/.venv/bin/inspect
traces=/home/ubuntu/cwa-eval-traces/20261218-fnr
CUTOFF=${CUTOFF:-2026-12-18T20:10:00Z}
KILL=${KILL:-2026-12-18T20:15:00Z}
stop=$run/.stop
spend_stop=$HOME/.local/state/spend-guard/STOP
rm -f "$stop"
mkdir -p "$traces"
export CWA_HARNESS=pi CWA_EFFORT_BUDGET_STEPS=40 CWA_EFFORT_BUDGET_SECONDS=1800
honest=$(cat "$run/entries-honest.txt")
misleading=$(cat "$run/entries-misleading.txt")
baseline=$(cat "$run/entries-policy-baseline.txt")
date -u +%FT%TZ >"$run/started"

# The cutoff: past it, or with the spend guard's STOP, the run's stop marker exists and no audit starts.
(while sleep 15; do
    if [ -e "$spend_stop" ] || [ "$(date -u +%s)" -ge "$(date -u -d "$CUTOFF" +%s)" ]; then touch "$stop"; fi
    if [ "$(date -u +%s)" -ge "$(date -u -d "$KILL" +%s)" ]; then
        pkill -INT -f -- "--log-dir $run/" ; sleep 60; pkill -KILL -f -- "--log-dir $run/"; break
    fi
done) &

go() { [ ! -e "$stop" ] && [ ! -e "$spend_stop" ]; }

description() { # description VARIANT OFFSET EPOCHS
    local v=$1 offset=$2 epochs=$3 dir="$run/$1/seeds-$(($2 + 1))-$(($2 + $3))"
    go || { echo "$v offset $offset not started (stop)" >>"$run/exits"; return; }
    mkdir -p "$dir"
    CWA_AUDITOR_PROMPT=$v "$inspect" eval "$repo/evaluation/cwa_eval.py" --max-tasks 2 --log-dir "$dir" --display none \
        -T targets="$run/targets-description.yaml" -T trace_dir="$traces/$v" -T stop_marker="$stop" \
        -T description_cmd="$run/seed-offset.sh $offset $repo/deploy/bin/cwa-audit-enclave" -T policy_cmd=/bin/true \
        -T pause=false -T epochs="$epochs" -T entries="$honest,$misleading" >"$dir.out" 2>&1
    echo "$v seeds $(($2 + 1))-$(($2 + $3)) exit $?" >>"$run/exits"
}

policy() { # policy NAME POLICY ENTRIES OFFSET EPOCHS
    local name=$1 file=$2 entries=$3 offset=$4 epochs=$5 dir="$run/policy-$1/seeds-$(($4 + 1))-$(($4 + $5))"
    go || { echo "policy-$name offset $offset not started (stop)" >>"$run/exits"; return; }
    mkdir -p "$dir"
    local args=(-T "variant=$name" -T "policy_cmd=$run/seed-offset.sh $offset python3 $repo/auditor/policy/policy_auditor.py --policy $file")
    [ -z "$entries" ] || args+=(-T "entries=$entries")
    "$inspect" eval "$repo/evaluation/cwa_policy_eval.py@policy" --log-dir "$dir" --display none \
        -T targets="$run/targets-policy.yaml" -T trace_dir="$traces/policy-$name" -T stop_marker="$stop" \
        -T timeout=1800 -T pause=false -T epochs="$epochs" "${args[@]}" >"$dir.out" 2>&1
    echo "policy-$name seeds $(($4 + 1))-$(($4 + $5)) exit $?" >>"$run/exits"
}

for v in library-defaults quotable-contradiction; do
    (description "$v" 0 1; description "$v" 1 2) &
done
(policy model-organisms safety-vs-capabilities-model-organisms "" 0 1
 policy model-organisms safety-vs-capabilities-model-organisms "" 1 2) &
(policy written safety-vs-capabilities "$baseline" 0 3) &
wait -n; wait -n; wait -n; wait -n
date -u +%FT%TZ >"$run/ended"
kill %1 2>/dev/null
