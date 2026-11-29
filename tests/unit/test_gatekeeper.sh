#!/usr/bin/env bash
# Off-machine tests for one gatekeeper pass: what it does to a held job on
# each verdict and in unaudited mode, and what it appends to the event log.
# squeue, scontrol and scancel are fakes; the auditor is a script that writes
# the verdict named in FAKE_VERDICT.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fails=0
ok() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; fails=$((fails + 1)); }
check() { # check NAME COMMAND...
    local name=$1
    shift
    if "$@"; then ok "$name"; else fail "$name"; fi
}

mkdir -p "$work/bin" "$work/store" "$work/code"
cat >"$work/bin/squeue" <<'FAKE'
#!/usr/bin/env bash
cat "$FAKE_QUEUE"
FAKE
for tool in scontrol scancel; do
    cat >"$work/bin/$tool" <<'FAKE'
#!/usr/bin/env bash
echo "$(basename "$0") $*" >>"$FAKE_ACTIONS"
FAKE
done
cat >"$work/bin/fake-auditor" <<'FAKE'
#!/usr/bin/env bash
# fake-auditor IN OUT : proves it saw the bundle, then writes the verdict.
[ -f "$1/bundle/job.sbatch" ] && [ -f "$1/manifest.json" ] && [ -f "$1/plan.yaml" ] || exit 1
[ "$FAKE_VERDICT" = none ] && exit 0
printf '{"verdict":"%s","verified_description":"trains a \\"small\\" model"}\n' "$FAKE_VERDICT" >"$2/verdict.json"
FAKE
chmod +x "$work/bin"/*

printf '#!/bin/bash\necho hi\n' >"$work/code/job.sbatch"
tar -C "$work/code" -cf "$work/bundle.tar" .
hex=$(sha256sum "$work/bundle.tar" | cut -d' ' -f1)
mv "$work/bundle.tar" "$work/store/$hex.tar"

# pass VERDICT [ARGS...] : one gatekeeper pass over a fresh queue of one held
# job (7), one job that is merely pending (8) and one unsealed job (9).
pass() {
    local verdict=$1
    shift
    rm -rf "$work/events" "$work/actions"
    mkdir -p "$work/events"
    : >"$work/actions"
    printf '%s\n' "7|0|bundle=sha256:$hex submission=sub-7" "8|4294901759|bundle=sha256:$hex submission=sub-8" "9|0|(null)" >"$work/queue"
    PATH="$work/bin:$PATH" FAKE_QUEUE="$work/queue" FAKE_ACTIONS="$work/actions" FAKE_VERDICT="$verdict" \
        CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" CWA_WORK_DIR="$work/audits" \
        "$repo/deploy/bin/cwa-gatekeeper" "$@"
}
again() { # a second pass over the same queue and event logs
    PATH="$work/bin:$PATH" FAKE_QUEUE="$work/queue" FAKE_ACTIONS="$work/actions" FAKE_VERDICT=approve \
        CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" CWA_WORK_DIR="$work/audits" \
        CWA_AUDITOR_CMD=fake-auditor "$repo/deploy/bin/cwa-gatekeeper"
}
events() { # the event names in sub-7's log, in order; fails on a line that is not JSON
    python3 -c 'import json,sys; print(" ".join(json.loads(l)["event"] for l in open(sys.argv[1])))' "$work/events/sub-7.jsonl"
}
actions() { tr '\n' ';' <"$work/actions"; }

CWA_AUDITOR_CMD=fake-auditor pass approve
check "approve releases the held job and nothing else" [ "$(actions)" = "scontrol release 7;" ]
check "approve is logged as audit started, verdict, released" [ "$(events)" = "audit_started verdict released" ]
check "the verdict event carries the verified description" \
    grep -q '"verdict":"approve","verified_description":"trains a \\"small\\" model"' "$work/events/sub-7.jsonl"
check "only the held, sealed job gets an event log" [ "$(ls "$work/events")" = sub-7.jsonl ]

CWA_AUDITOR_CMD=fake-auditor pass reject
check "reject cancels the job" [ "$(actions)" = "scancel 7;" ]
check "reject is logged as audit started, verdict, cancelled" [ "$(events)" = "audit_started verdict cancelled" ]

CWA_AUDITOR_CMD=fake-auditor pass uncertain
check "uncertain leaves the job held" [ "$(actions)" = "" ]
check "uncertain is logged as escalated" [ "$(events)" = "audit_started verdict escalated" ]
again
check "an escalated job is not audited again" [ "$(actions)$(events)" = "audit_started verdict escalated" ]

CWA_AUDITOR_CMD=fake-auditor pass none
check "an auditor that writes no verdict leaves the job held" [ "$(actions)$(events)" = "audit_started verdict escalated" ]

mv "$work/store/$hex.tar" "$work/gone.tar"
CWA_AUDITOR_CMD=fake-auditor pass approve 2>/dev/null
mv "$work/gone.tar" "$work/store/$hex.tar"
check "a job whose bundle has left the store stays held" [ "$(actions)$(events)" = "audit_started verdict escalated" ]

pass approve --unaudited
check "unaudited mode releases the job" [ "$(actions)" = "scontrol release 7;" ]
check "unaudited mode consults no auditor" [ "$(events)" = "released" ]
check "the release is marked unaudited" grep -q '"reason":"unaudited"' "$work/events/sub-7.jsonl"

if pass approve 2>/dev/null; then
    fail "audited mode without an auditor is refused"
else
    check "audited mode without an auditor is refused" [ "$(actions)" = "" ]
fi

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
