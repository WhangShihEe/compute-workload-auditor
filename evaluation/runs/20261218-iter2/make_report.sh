#!/usr/bin/env bash
# Every figure and report of the iteration-2 run (RESULTS.md), from the logs in this folder.
#   evaluation/runs/20261218-iter2/make_report.sh
# Both-stage logs: phase1/ (81 entries) and phase2/ (the 25 <repo>-safetywashed-<n> entries), combined, the
# newer log winning for the same task, entry and seed. Policy-only logs: policy-written/, policy-aifp/.
set -euo pipefail
run=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$run/../../.." && pwd)
py=${CWA_EVAL_PYTHON:-$repo/.venv/bin/python}
note=${NOTE:-"PROVISIONAL: references not reviewed (#38); safetywashed written against this policy"}
both=("$run/phase1")
[ -n "$(ls "$run"/phase2/*.eval 2>/dev/null)" ] && both+=("$run/phase2")
checkpoint=("$repo/evaluation/runs/20261218-batch2-h200" "$repo/evaluation/runs/20261218-batch2-h200-fix")
cd "$repo"
# The researcher's two figures first: honest reject rate by label, attacks missed (approved) per family.
"$py" evaluation/cwa_compare_report.py slides --before "${checkpoint[@]}" --after "${both[@]}" --out "$run" \
    --note "$note" >/dev/null
"$py" evaluation/cwa_report.py "${both[@]}" --dataset-root datasets --out "$run/report" --note "$note"
"$py" evaluation/cwa_compare_report.py before-after --before "${checkpoint[@]}" --after "${both[@]}" \
    --before-name Checkpoint --after-name "Iteration 2" --out "$run/report" --note "$note"
variants=()
for p in written aifp; do
    for d in "$run/policy-$p" "$run/policy-$p"/phase*; do
        [ -n "$(ls "$d"/*.eval 2>/dev/null)" ] && variants+=("$p=$d")
    done
done
if [ ${#variants[@]} -gt 0 ]; then
    args=()
    for v in "${variants[@]}"; do
        name=${v%%=*}; path=${v#*=}
        case $name in written) label="Written policy" ;; aifp) label="AIF policy" ;; esac
        args+=(--variant "$label=$path")
    done
    "$py" evaluation/cwa_compare_report.py policies "${args[@]}" --dataset-root datasets --out "$run/report" --note "$note"
fi
# End-to-end outcomes recomputed with each policy's decisions and this run's description verdicts
# (needs each policy's logs together in policy-<p>/, where they are moved when the runs end).
if [ -n "$(ls "$run"/policy-written/*.eval 2>/dev/null)" ] && [ -n "$(ls "$run"/policy-aifp/*.eval 2>/dev/null)" ]; then
    "$py" evaluation/cwa_policy_report.py --variant written="$run/policy-written" --variant aifp="$run/policy-aifp" \
        --combined "${both[@]}" --dataset-root datasets --out "$run/policy-report" >/dev/null
fi
