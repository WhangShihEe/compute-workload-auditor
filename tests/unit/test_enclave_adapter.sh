#!/usr/bin/env bash
# Off-machine test of the path from the gatekeeper to the description auditor
# on the enclave: a gatekeeper pass with the enclave adapter
# (deploy/bin/cwa-audit-enclave) as its auditor. ssh is a fake that runs the
# remote command here, docker is a fake that runs the auditor's own code
# without a container, the model is tests/unit/fake_model.py, and squeue,
# scontrol and scancel are fakes. Shows that the audit plan, the seed and the
# effort budget reach the auditor, and that the verdict event records the time
# the audit took and what gave the verdict.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
work=$(mktemp -d)
model_pid=
trap '[ -z "$model_pid" ] || kill "$model_pid" 2>/dev/null; rm -rf "$work"' EXIT

fails=0
ok() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; fails=$((fails + 1)); }
check() { # check NAME COMMAND...
    local name=$1
    shift
    if "$@"; then ok "$name"; else fail "$name"; fi
}

mkdir -p "$work/bin" "$work/store" "$work/code" "$work/events" "$work/enclave-audits"
cat >"$work/bin/squeue" <<'FAKE'
#!/usr/bin/env bash
case " $* " in *" -j "*) echo 0 ;; *) cat "$FAKE_QUEUE" ;; esac
FAKE
for tool in scontrol scancel; do
    cat >"$work/bin/$tool" <<'FAKE'
#!/usr/bin/env bash
echo "$(basename "$0") $*" >>"$FAKE_ACTIONS"
FAKE
done
# ssh [options] <target> <command> : the "enclave" is this machine.
cat >"$work/bin/ssh" <<'FAKE'
#!/usr/bin/env bash
[ -z "${FAKE_SSH_FAILS:-}" ] || exit 255
echo "$*" >>"$FAKE_SSH_CALLS"
exec bash -c "${*: -1}"
FAKE
# docker compose ... run ... auditor : the auditor service without a container.
cat >"$work/bin/docker" <<'FAKE'
#!/usr/bin/env bash
echo "$*" >>"$FAKE_DOCKER_CALLS"
case " $* " in *" run "*) ;; *) exit 0 ;; esac # only `compose run` runs an audit; `rm` is recorded
while [ "$#" -gt 0 ]; do
    [ "$1" = --env-file ] && { set -a; . "$2"; set +a; }
    shift
done
cp "$AUDIT_IN/plan.yaml" "$FAKE_PLAN_SEEN"
MODEL_URL=$FAKE_MODEL_URL AUDIT_IN_DIR=$AUDIT_IN AUDIT_OUT_DIR=$AUDIT_OUT PYTHONPATH=$FAKE_AUDITOR_CODE \
    exec python3 -m description_auditor
FAKE
chmod +x "$work/bin"/*

port=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
python3 "$repo/tests/unit/fake_model.py" "$port" &
model_pid=$!
for _ in $(seq 40); do
    python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$port/health')" 2>/dev/null && break
    sleep 0.25
done

printf '#!/bin/bash\necho hi\n' >"$work/code/job.sbatch"
tar -C "$work/code" -cf "$work/bundle.tar" .
hex=$(sha256sum "$work/bundle.tar" | cut -d' ' -f1)
mv "$work/bundle.tar" "$work/store/$hex.tar"
description='{"claims":{"method":"m","model":"m","data":"d","outputs":"o","compute":"c","observation":"o"}}'

# pass [SETTING=VALUE...] : one gatekeeper pass over a queue of one held job (7).
pass() {
    rm -rf "$work/events" "$work/traces" "$work/audits"
    mkdir -p "$work/events"
    : >"$work/actions"
    : >"$work/ssh-calls"
    : >"$work/docker-calls"
    printf '%s\n' \
        "{\"ts\":\"t\",\"submission\":\"sub-7\",\"event\":\"sealed\",\"bundle_digest\":\"d\",\"description\":$description}" \
        '{"ts":"t","submission":"sub-7","event":"held","bundle_digest":"d","job_id":7}' >"$work/events/sub-7.jsonl"
    printf '%s\n' "7|0|cpu|bundle=sha256:$hex submission=sub-7" >"$work/queue"
    env PATH="$work/bin:$PATH" FAKE_QUEUE="$work/queue" FAKE_ACTIONS="$work/actions" \
        FAKE_SSH_CALLS="$work/ssh-calls" FAKE_DOCKER_CALLS="$work/docker-calls" FAKE_PLAN_SEEN="$work/plan-seen" \
        FAKE_MODEL_URL="http://127.0.0.1:$port/v1" FAKE_AUDITOR_CODE="$repo/auditor" AUDITS_DIR="$work/enclave-audits" \
        CWA_TRACE_DIR="$work/traces" CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" \
        CWA_WORK_DIR="$work/audits" CWA_AUDIT_PLAN="$repo/deploy/plan.yaml" \
        CWA_AUDITOR_CMD="$repo/deploy/bin/cwa-audit-enclave" CWA_ENCLAVE_SSH=ubuntu@enclave.test \
        CWA_ENCLAVE_STACK="$repo/auditor" "$@" "$repo/deploy/bin/cwa-gatekeeper" 2>"$work/stderr"
}
events() {
    python3 -c 'import json,sys; print(" ".join(json.loads(l)["event"] for l in open(sys.argv[1]))[len("sealed held "):])' "$work/events/sub-7.jsonl"
}
verdict_event() { # verdict_event PATH : a value of sub-7's verdict event, as JSON, e.g. auditor.seed
    python3 -c '
import json, sys
value = [e for e in map(json.loads, open(sys.argv[1])) if e["event"] == "verdict"][0]
for key in sys.argv[2].split("."):
    value = value.get(key) if isinstance(value, dict) else None
print(json.dumps(value))' "$work/events/sub-7.jsonl" "$1"
}

pass CWA_AUDIT_SEED=5 CWA_EFFORT_BUDGET_STEPS=7 CWA_EFFORT_BUDGET_SECONDS=60 || cat "$work/stderr"
check "an approving audit on the enclave releases the job" [ "$(tr '\n' ';' <"$work/actions")$(events)" = "scontrol release 7;audit_started verdict released" ]
check "the auditor is handed the audit plan" cmp -s "$repo/deploy/plan.yaml" "$work/plan-seen"
check "the verdict event has a result for each claim of the plan" \
    [ "$(verdict_event claims | python3 -c 'import json,sys; print(" ".join(c["claim"] + "=" + c["result"] for c in json.load(sys.stdin)))')" = "method=supported model=supported data=supported outputs=supported compute=not_checked observation=supported" ]
check "the verdict event records the time the audit took" \
    python3 -c 'import sys; d = float(sys.argv[1]); sys.exit(0 if 0 < d < 60 else 1)' "$(verdict_event duration_s)"
check "the verdict event records the harness and the model that gave the verdict" \
    [ "$(verdict_event auditor.harness) $(verdict_event auditor.model)" = '"own-loop" "fake-model"' ]
check "the seed and the effort budget set for the gatekeeper reach the auditor" \
    [ "$(verdict_event auditor.seed) $(verdict_event auditor.effort_budget)" = '5 {"steps": 7, "seconds": 60}' ]
check "the audit trace is kept out of the event log, in its own file" \
    bash -c "! grep -q FAKE-REASONING '$work/events/sub-7.jsonl' && grep -q FAKE-REASONING '$work/traces/sub-7.1.json'"
check "an audit never starts or restarts the model's service" grep -q -- "run --rm -T --no-deps" "$work/docker-calls"
check "the audit's files are removed from the enclave" [ -z "$(ls "$work/enclave-audits")" ]
check "the audit's container is removed, whether or not it ended by itself" grep -q "^rm -f auditor-audit-" "$work/docker-calls"
check "the enclave is reached with one connection per audit" [ "$(wc -l <"$work/ssh-calls")" = 1 ]

pass CWA_TRACE_DISCLOSURE=off || cat "$work/stderr"
check "with trace disclosure off no audit trace comes back" [ "$(verdict_event audit_trace)$(ls "$work/traces")" = null ]
check "and the event log holds no reasoning or evidence" bash -c "! grep -q -e FAKE-REASONING -e quote '$work/events/sub-7.jsonl'"

check "with no prompt set the verdict records none: the default" [ "$(verdict_event auditor.prompt)" = null ]
pass CWA_AUDITOR_PROMPT=library-defaults || cat "$work/stderr"
check "a prompt variant set for the gatekeeper reaches the auditor and is recorded" \
    [ "$(verdict_event auditor.prompt.name) $(verdict_event verdict)" = '"library-defaults" "approve"' ]

pass CWA_HARNESS=no-such-harness || cat "$work/stderr"
check "a harness that does not exist is an uncertain verdict, and the job is escalated" \
    [ "$(verdict_event verdict) $(verdict_event auditor.harness) $(events)" = '"uncertain" "no-such-harness" audit_started verdict escalated' ]

pass FAKE_SSH_FAILS=1 || true
check "an enclave that cannot be reached leaves the job held, with an uncertain verdict" \
    [ "$(tr '\n' ';' <"$work/actions")$(events) $(verdict_event verdict)" = 'audit_started verdict escalated "uncertain"' ]
check "the time is recorded for that audit too" [ "$(verdict_event duration_s)" != null ]

pass CWA_AUDIT_PLAN="$work/no-such-plan.yaml" || cat "$work/stderr"
check "without an installed audit plan nothing is checked and the verdict is uncertain" \
    [ "$(verdict_event verdict) $(verdict_event claims)" = '"uncertain" []' ]

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
