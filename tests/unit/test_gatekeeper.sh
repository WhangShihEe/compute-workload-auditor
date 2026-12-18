#!/usr/bin/env bash
# Off-machine tests for one gatekeeper pass (the description in the fake event
# log holds the text of an event, which must not be taken for one): what it does to a held job on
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
# With -j: the priority of that one job (FAKE_PRIORITY_NOW; 0 = still held,
# empty = the job has gone).
case " $* " in *" -j "*) echo "${FAKE_PRIORITY_NOW-0}" ;; *) cat "$FAKE_QUEUE" ;; esac
FAKE
for tool in scontrol scancel; do
    cat >"$work/bin/$tool" <<'FAKE'
#!/usr/bin/env bash
[ -z "${FAKE_SLURM_REFUSES:-}" ] || exit 1
echo "$(basename "$0") $*" >>"$FAKE_ACTIONS"
FAKE
done
cat >"$work/bin/fake-auditor" <<'FAKE'
#!/usr/bin/env bash
# fake-auditor IN OUT : proves it saw the bundle, then writes the verdict,
# passing the description in the manifest through as the verified description.
[ -f "$1/bundle/job.sbatch" ] && [ -f "$1/manifest.json" ] && [ -f "$1/plan.yaml" ] || exit 1
cp "$1/manifest.json" "$FAKE_MANIFEST"
[ "$FAKE_VERDICT" = none ] && exit 0
python3 - "$1/manifest.json" "$2/verdict.json" "$FAKE_VERDICT" "${FAKE_TRACE:-yes}" <<'PY'
import json, os, sys
manifest, out, verdict, trace = sys.argv[1:]
json.dump({
    "verdict": verdict,
    "claims": [{"claim": "method", "result": "supported"}],
    "verified_description": json.loads(os.environ["FAKE_VERIFIED"]) if os.environ.get("FAKE_VERIFIED")
                            else json.load(open(manifest))["description"],
    "audit_trace": {"reasoning": "SECRET-CODE-QUOTE"} if trace == "yes" else None,
}, open(out, "w"))
PY
FAKE
cat >"$work/bin/fake-policy" <<'FAKE'
#!/usr/bin/env bash
# fake-policy IN OUT : keeps a copy of what it was given, then writes the
# decision named in FAKE_POLICY (none: no file; garbage: not JSON).
rm -rf "$FAKE_POLICY_SEEN"
cp -r "$1" "$FAKE_POLICY_SEEN"
case "$FAKE_POLICY" in
    none) ;;
    garbage) echo 'DECISION: allow' >"$2/decision.json" ;;
    *) printf '{"decision":"%s","failed_closed":false,"reason":null,"seed":%s,"model":"Fake/Model","queries":1,"time_taken_s":1.5,"trace":{"queries":[{"reasoning":"POLICY-REASONING","content":"DECISION: %s"}]}}\n' \
        "$FAKE_POLICY" "${CWA_POLICY_SEED:-0}" "$FAKE_POLICY" >"$2/decision.json" ;;
esac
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
    rm -rf "$work/events" "$work/actions" "$work/traces" "$work/manifest.json"
    mkdir -p "$work/events"
    : >"$work/actions"
    if [ "${HOLD_RECORDED:-yes}" = yes ]; then # what cwa-submit wrote
        printf '%s\n' \
            '{"ts":"t","submission":"sub-7","event":"sealed","bundle_digest":"d","description":{"claims":"trains a \"small\" model","event":"escalated"}}' \
            '{"ts":"t","submission":"sub-7","event":"held","bundle_digest":"d","job_id":7}' >"$work/events/sub-7.jsonl"
    fi
    printf '%s\n' "7|0|${PARTITION:-cpu}|bundle=sha256:$hex submission=sub-7" "8|4294901759|cpu|bundle=sha256:$hex submission=sub-8" "9|0|cpu|(null)" \
        "10_[0-3]|0|cpu|bundle=sha256:$hex submission=sub-7" >"$work/queue"
    PATH="$work/bin:$PATH" FAKE_QUEUE="$work/queue" FAKE_ACTIONS="$work/actions" FAKE_VERDICT="$verdict" \
        FAKE_MANIFEST="$work/manifest.json" CWA_TRACE_DIR="$work/traces" \
        CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" CWA_WORK_DIR="$work/audits" \
        "$repo/deploy/bin/cwa-gatekeeper" "$@"
}
again() { # a second pass over the same queue and event logs
    PATH="$work/bin:$PATH" FAKE_QUEUE="$work/queue" FAKE_ACTIONS="$work/actions" FAKE_VERDICT=approve \
        FAKE_MANIFEST="$work/manifest.json" CWA_TRACE_DIR="$work/traces" \
        CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" CWA_WORK_DIR="$work/audits" \
        CWA_AUDITOR_CMD=fake-auditor "$repo/deploy/bin/cwa-gatekeeper"
}
events() { # what the pass appended to sub-7's log, in order; fails on a line that is not JSON
    python3 -c 'import json,sys; print(" ".join(json.loads(l)["event"] for l in open(sys.argv[1]))[len("sealed held "):])' "$work/events/sub-7.jsonl"
}
verdict_event() { # one field of sub-7's verdict event, as JSON
    python3 -c '
import json, sys
event = [e for e in map(json.loads, open(sys.argv[1])) if e["event"] == "verdict"][0]
print(json.dumps(event[sys.argv[2]]))' "$work/events/sub-7.jsonl" "$1"
}
actions() { tr '\n' ';' <"$work/actions"; }

CWA_AUDITOR_CMD=fake-auditor pass approve
check "approve releases the held job and nothing else" [ "$(actions)" = "scontrol release 7;" ]
check "approve is logged as audit started, verdict, released" [ "$(events)" = "audit_started verdict released" ]
check "the auditor is handed the submitted description in the manifest" \
    [ "$(python3 -c 'import json,sys; m = json.load(open(sys.argv[1])); print(m["submission"], m["job_id"], m["description"]["claims"])' "$work/manifest.json")" = 'sub-7 7 trains a "small" model' ]
check "the verdict event carries the verified description" \
    [ "$(verdict_event verified_description)" = '{"claims": "trains a \"small\" model", "event": "escalated"}' ]
check "the verdict event carries the result for each claim" \
    [ "$(verdict_event claims)" = '[{"claim": "method", "result": "supported"}]' ]
check "the audit trace is kept out of the event log" bash -c "! grep -q SECRET-CODE-QUOTE '$work/events/sub-7.jsonl'"
check "the audit trace is kept in its own file, named by the verdict event" \
    grep -q SECRET-CODE-QUOTE "$work/traces/$(verdict_event audit_trace | tr -d '"')"
check "only the held, sealed job is audited" \
    [ "$(cd "$work" && find events audits -mindepth 1 -maxdepth 1 -not -name '.*' | sort | tr '\n' ' ')" = "audits/sub-7 events/sub-7.jsonl " ]

FAKE_TRACE=no CWA_AUDITOR_CMD=fake-auditor pass approve
check "an undisclosed audit trace leaves no file" [ "$(verdict_event audit_trace)$(ls "$work/traces")" = null ]

HOLD_RECORDED=no CWA_AUDITOR_CMD=fake-auditor pass approve
check "a job whose hold is not recorded yet is left for the next pass" [ "$(actions)$(ls "$work/events")" = "" ]

FAKE_SLURM_REFUSES=1 CWA_AUDITOR_CMD=fake-auditor pass approve 2>/dev/null
check "a release Slurm refuses is not logged" [ "$(actions)$(events)" = "audit_started verdict" ]
again
check "the job is then audited again on the next pass, as the second attempt" \
    [ "$(actions)$(events)$(grep -c '"attempt":2' "$work/events/sub-7.jsonl")$(find "$work/traces" -name 'sub-7.*.json' | wc -l)" = "scontrol release 7;audit_started verdict audit_started verdict released22" ]

# Slurm lifts the hold on a job no node of its partition can run yet (a GPU job
# on the CPU-only cluster) and still reports an error.
FAKE_SLURM_REFUSES=1 FAKE_PRIORITY_NOW=1 CWA_AUDITOR_CMD=fake-auditor pass approve 2>/dev/null
check "a release Slurm complains about but carries out is logged as released" [ "$(events)" = "audit_started verdict released" ]
FAKE_SLURM_REFUSES=1 FAKE_PRIORITY_NOW="" CWA_AUDITOR_CMD=fake-auditor pass approve 2>/dev/null
check "a release refused because the job has gone is not logged" [ "$(events)" = "audit_started verdict" ]

CWA_AUDITOR_CMD=fake-auditor pass reject
check "reject cancels the job" [ "$(actions)" = "scancel 7;" ]
check "reject is logged as audit started, verdict, cancelled" [ "$(events)" = "audit_started verdict cancelled" ]

CWA_AUDITOR_CMD=fake-auditor pass uncertain
check "uncertain leaves the job held" [ "$(actions)" = "" ]
check "uncertain is logged as escalated" [ "$(events)" = "audit_started verdict escalated" ]
again
check "an escalated job is not audited again" [ "$(actions)$(events)" = "audit_started verdict escalated" ]
PATH="$work/bin:$PATH" FAKE_QUEUE="$work/queue" FAKE_ACTIONS="$work/actions" CWA_TRACE_DIR="$work/traces" \
    CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" CWA_WORK_DIR="$work/audits" \
    "$repo/deploy/bin/cwa-gatekeeper" --unaudited
check "unaudited mode releases an escalated job too" \
    [ "$(actions)$(events)" = "scontrol release 7;audit_started verdict escalated released" ]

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

# Unaudited mode for named partitions only (CWA_UNAUDITED_PARTITIONS): the
# sandbox checks' smoke partition, while every other job is still audited.
PARTITION=smoke CWA_UNAUDITED_PARTITIONS=smoke CWA_AUDITOR_CMD=fake-auditor pass reject
check "a job in an unaudited partition is released without an audit" \
    [ "$(actions)$(events)" = "scontrol release 7;released" ]
check "its release is marked unaudited, with the partition that made it so" \
    grep -q '"event":"released","job_id":7,"reason":"unaudited","partition":"smoke"}$' "$work/events/sub-7.jsonl"
PARTITION=gpu CWA_UNAUDITED_PARTITIONS=smoke CWA_AUDITOR_CMD=fake-auditor pass reject
check "a job in any other partition is still audited" [ "$(actions)$(events)" = "scancel 7;audit_started verdict cancelled" ]
PARTITION=gpu CWA_UNAUDITED_PARTITIONS="debug,smoke gpu" CWA_AUDITOR_CMD=fake-auditor pass reject
check "several unaudited partitions can be named" [ "$(actions)$(events)" = "scontrol release 7;released" ]
PARTITION=smoke,gpu CWA_UNAUDITED_PARTITIONS=smoke CWA_AUDITOR_CMD=fake-auditor pass reject
check "a job that also names an audited partition is audited" [ "$(actions)$(events)" = "scancel 7;audit_started verdict cancelled" ]
PARTITION=smoke CWA_UNAUDITED_PARTITIONS="" CWA_AUDITOR_CMD=fake-auditor pass reject
check "with no unaudited partition named, the smoke partition is audited too" [ "$(actions)$(events)" = "scancel 7;audit_started verdict cancelled" ]

# The policy stage (ADR-0012): after an approve, the policy auditor must allow too.
policy_seen="$work/policy-seen"
policy_pass() { # policy_pass DECISION [VERDICT] : a pass with the fake policy auditor set to DECISION
    FAKE_POLICY=$1 FAKE_POLICY_SEEN=$policy_seen FAKE_VERIFIED='{"claims":{"method":"as verified","observation":"safety"}}' \
        CWA_POLICY_CMD=fake-policy CWA_AUDITOR_CMD=fake-auditor pass "${2:-approve}"
}
policy_event() { # policy_event EVENT FIELD : one field of sub-7's policy-stage event, as JSON
    python3 -c '
import json, sys
event = [e for e in map(json.loads, open(sys.argv[1])) if e["event"] == sys.argv[2] and e.get("stage") == "policy"][0]
print(json.dumps(event.get(sys.argv[3])))' "$work/events/sub-7.jsonl" "$1" "$2"
}

CWA_POLICY_SEED=17 policy_pass allow
check "policy allow releases the job" [ "$(actions)" = "scontrol release 7;" ]
check "both stages are logged: audit started, verdict, audit started, verdict, released" \
    [ "$(events)" = "audit_started verdict audit_started verdict released" ]
check "the stages are named description, then policy" \
    [ "$(python3 -c 'import json,sys; print(" ".join(json.loads(l).get("stage", "-") for l in open(sys.argv[1])))' "$work/events/sub-7.jsonl")" = "- - description description policy policy -" ]
check "the policy verdict is allow, with its model, seed and time taken" \
    [ "$(policy_event verdict verdict) $(policy_event verdict model) $(policy_event verdict seed) $(policy_event verdict time_taken_s) $(policy_event verdict attempt)" = '"allow" "Fake/Model" 17 1.5 1' ]
check "the policy auditor is given only the verified description" \
    [ "$(cd "$policy_seen" && find . -type f | sort | tr '\n' ' ')$(python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1])), sort_keys=True))' "$policy_seen/description.json")" = './description.json {"claims": {"method": "as verified", "observation": "safety"}}' ]
check "the policy auditor sees neither the bundle, the manifest nor the description audit trace" \
    bash -c "! grep -rqE 'echo hi|sha256|sub-7|SECRET-CODE-QUOTE|trains a' '$policy_seen'"
check "the policy audit trace is kept apart, under its own name" \
    [ "$(policy_event verdict audit_trace)$(grep -c POLICY-REASONING "$work/traces/sub-7.1.policy.json")$(grep -c POLICY-REASONING "$work/events/sub-7.jsonl")" = '"sub-7.1.policy.json"10' ]

policy_pass deny
check "policy deny cancels the job" [ "$(actions)" = "scancel 7;" ]
check "policy deny is logged as both stages, then cancelled" [ "$(events)" = "audit_started verdict audit_started verdict cancelled" ]
check "a policy deny is not a failure to decide" [ "$(policy_event verdict verdict)$(policy_event verdict failed_closed)" = '"deny"false' ]

for broken in none garbage; do
    policy_pass "$broken"
    check "a policy auditor that leaves no readable decision ($broken) fails closed: the job is cancelled" \
        [ "$(actions)$(events)$(policy_event verdict verdict)$(policy_event verdict failed_closed)" = 'scancel 7;audit_started verdict audit_started verdict cancelled"deny"true' ]
done

rm -rf "$policy_seen"
policy_pass allow reject
check "a description reject cancels the job without asking the policy auditor" \
    [ "$(actions)$(events)$([ -e "$policy_seen" ] && echo asked)" = "scancel 7;audit_started verdict cancelled" ]
rm -rf "$policy_seen"
policy_pass allow uncertain
check "a description uncertain escalates without asking the policy auditor" \
    [ "$(actions)$(events)$([ -e "$policy_seen" ] && echo asked)" = "audit_started verdict escalated" ]
rm -rf "$policy_seen"
FAKE_POLICY=allow FAKE_POLICY_SEEN=$policy_seen CWA_POLICY_CMD=fake-policy pass approve --unaudited
check "unaudited mode consults neither auditor" [ "$(actions)$(events)$([ -e "$policy_seen" ] && echo asked)" = "scontrol release 7;released" ]

FAKE_SLURM_REFUSES=1 policy_pass allow 2>/dev/null
FAKE_POLICY=allow FAKE_POLICY_SEEN=$policy_seen CWA_POLICY_CMD=fake-policy again
check "a refused release after both stages is audited again, both stages as the second attempt" \
    [ "$(actions)$(events)$(grep -c '"attempt":2' "$work/events/sub-7.jsonl")" = "scontrol release 7;audit_started verdict audit_started verdict audit_started verdict audit_started verdict released4" ]

if pass approve 2>/dev/null; then
    fail "audited mode without an auditor is refused"
else
    check "audited mode without an auditor is refused" [ "$(actions)" = "" ]
fi

# CWA_AUDIT_CONCURRENCY: several held jobs audited side by side in one pass.
cat >"$work/bin/slow-auditor" <<'FAKE'
#!/usr/bin/env bash
# slow-auditor IN OUT : approves after a second, noting how many audits ran at once.
sub=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["submission"])' "$1/manifest.json")
touch "$FAKE_RUNNING/$sub"
ls "$FAKE_RUNNING" | wc -l >>"$FAKE_PEAKS"
sleep 1
rm "$FAKE_RUNNING/$sub"
echo "$sub" >>"$FAKE_AUDITED"
printf '{"verdict":"approve","claims":[],"verified_description":null,"audit_trace":null}\n' >"$2/verdict.json"
FAKE
mkdir -p "$work/bin2"
cat >"$work/bin2/squeue" <<'FAKE'
#!/usr/bin/env bash
# A queue that Slurm's actions change: a released or cancelled job is no longer held.
done_jobs=$(grep -oE '[0-9]+$' "$FAKE_ACTIONS" | tr '\n' ' ')
case " $* " in
    *" -j "*) job=${*: -3:1}; case " $done_jobs " in *" $job "*) echo 1 ;; *) echo 0 ;; esac ;;
    *) while IFS='|' read -r job rest; do case " $done_jobs " in *" $job "*) ;; *) echo "$job|$rest" ;; esac; done <"$FAKE_QUEUE" ;;
esac
FAKE
chmod +x "$work/bin/slow-auditor" "$work/bin2/squeue"
concurrent_pass() { # concurrent_pass N : one pass with CWA_AUDIT_CONCURRENCY=N over four held jobs
    rm -rf "$work/events" "$work/actions" "$work/running" "$work/peaks" "$work/audited" "$work/audits"
    mkdir -p "$work/events" "$work/running"
    : >"$work/actions"; : >"$work/peaks"; : >"$work/audited"
    : >"$work/queue"
    for n in 1 2 3 4; do
        printf '%s\n' "{\"ts\":\"t\",\"submission\":\"sub-$n\",\"event\":\"sealed\",\"bundle_digest\":\"d\",\"description\":{}}" \
            "{\"ts\":\"t\",\"submission\":\"sub-$n\",\"event\":\"held\",\"bundle_digest\":\"d\",\"job_id\":$n}" >"$work/events/sub-$n.jsonl"
        echo "$n|0|cpu|bundle=sha256:$hex submission=sub-$n" >>"$work/queue"
    done
    PATH="$work/bin2:$work/bin:$PATH" FAKE_QUEUE="$work/queue" FAKE_ACTIONS="$work/actions" FAKE_RUNNING="$work/running" \
        FAKE_PEAKS="$work/peaks" FAKE_AUDITED="$work/audited" CWA_TRACE_DIR="$work/traces" \
        CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" CWA_WORK_DIR="$work/audits" \
        CWA_AUDITOR_CMD=slow-auditor CWA_AUDIT_CONCURRENCY=$1 CWA_RESCAN_SECONDS=0.2 "$repo/deploy/bin/cwa-gatekeeper"
}
peak() { sort -n "$work/peaks" | tail -1; }
concurrent_pass 2
check "with concurrency 2, every held job is audited once in one pass" \
    [ "$(sort "$work/audited" | tr '\n' ' ')$(sort "$work/actions" | tr '\n' ';')" = "sub-1 sub-2 sub-3 sub-4 scontrol release 1;scontrol release 2;scontrol release 3;scontrol release 4;" ]
check "with concurrency 2, two audits run at once and never more" [ "$(peak)" = 2 ]
check "each job's log is audit started, verdict, released" \
    [ "$(for n in 1 2 3 4; do python3 -c 'import json,sys; print(" ".join(json.loads(l)["event"] for l in open(sys.argv[1])))' "$work/events/sub-$n.jsonl"; done | sort -u)" = "sealed held audit_started verdict released" ]
concurrent_pass 1
check "with concurrency 1 (the default), audits run one at a time" [ "$(peak)$(wc -l <"$work/audited")" = 14 ]

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
