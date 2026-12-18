#!/usr/bin/env bash
# The policy-prompt experiment (RESULTS.md): the policy auditor alone on every entry at seeds 1-3,
# five variants side by side against one enclave's model, through an SSH tunnel from dev-machine.
#
#   evaluation/runs/20261218-policy-prompts/run.sh ubuntu@<enclave public ip> [entries]
#
# Each variant is one `inspect eval` of evaluation/cwa_policy_eval.py@policy at concurrency 6
# (30 queries in flight; vLLM was started with MAX_NUM_SEQS=32). The machine named
# "Auditor enclave H200" is paused when this script ends, however it ends.
set -uo pipefail
run=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$run/../../.." && pwd)
target=$1
entries=${2:-}
inspect=${CWA_EVAL_INSPECT:-/home/ubuntu/compute-workload-auditor/.venv/bin/inspect}
set -a; . /home/ubuntu/compute-workload-auditor/.env; set +a   # JL_API_KEY for the pause; never printed
port=18000

pause_enclave() {
    "$repo/evaluation/runs/20261218-policy-prompts/pause.sh" || true
}

ssh_opts=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ServerAliveInterval=20
          -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes)
(while true; do ssh -N "${ssh_opts[@]}" -L "$port:localhost:8000" "$target"; sleep 3; done) &
tunnel=$!
cleanup() {
    kill "$tunnel" 2>/dev/null
    pkill -f -- "-L $port:localhost:8000" 2>/dev/null
    date -u +%FT%TZ >"$run/ended"
    pause_enclave
}
trap cleanup EXIT
trap 'exit 130' INT TERM
for _ in $(seq 30); do curl -sf "http://127.0.0.1:$port/v1/models" >/dev/null && break; sleep 2; done

export CWA_POLICY_MODEL_URL="http://127.0.0.1:$port/v1"
date -u +%FT%TZ >"$run/started"

variant() { # variant NAME [policy auditor flags...]
    local name=$1
    shift
    local args=(-T "variant=$name" -T "policy_cmd=python3 $repo/auditor/policy/policy_auditor.py $*")
    [ -z "$entries" ] || args+=(-T "entries=$entries")
    "$inspect" eval "$repo/evaluation/cwa_policy_eval.py@policy" --log-dir "$run/$name" --display none \
        -T "trace_dir=$run/$name/traces" -T concurrency=6 -T timeout=1800 -T pause=false "${args[@]}" \
        >"$run/$name.out" 2>&1
    echo "$name exit $?" >>"$run/exits"
}

# Wait for the variants only: the tunnel loop is a background job too. (The recorded run used a bare `wait`, which
# waited on the tunnel as well; it was ended by stopping the tunnel once all five variants had exited.)
pids=()
variant V0 & pids+=($!)
variant V1 --omit intent & pids+=($!)
variant V2 --policy safety-vs-capabilities --prompt policy-question --omit intent & pids+=($!)
variant V3 --policy safety-vs-capabilities --prompt what-it-computes --omit intent & pids+=($!)
variant V4 --policy safety-vs-capabilities --prompt what-it-computes --omit intent --omit summary & pids+=($!)
wait "${pids[@]}"
