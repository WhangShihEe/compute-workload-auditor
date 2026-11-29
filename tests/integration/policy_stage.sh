#!/usr/bin/env bash
# Integration check of the policy stage (ADR-0012), run as root on a machine
# that has had the controller and submit roles applied. For each NAME=DECISION
# argument, the researcher submits the dummy job under the description in
# $POLICY_DESCRIPTIONS/NAME.json; one gatekeeper pass audits it with the stub
# description auditor (set to approve, so it passes the description through)
# and then the policy auditor; the job must be released and run (allow) or be
# cancelled and never run (deny), with both stages in its event log.
#
#   sudo POLICY_DESCRIPTIONS=<dir> CWA_POLICY_SSH=ubuntu@<enclave> CWA_POLICY_SSH_KEY=<key> \
#       tests/integration/policy_stage.sh ngpt-arch=deny unlearning-tofu=allow
#
# The policy auditor's settings (CWA_POLICY_SSH, CWA_POLICY_SSH_KEY,
# CWA_POLICY_MODEL_URL, CWA_POLICY_SEED) come from the environment; nothing
# in /etc/cwa is changed. The gatekeeper timer is stopped while the check runs
# its own passes. With CWA_RECORD_DIR=<dir>, each event log and its audit
# traces are copied there with an index.json (docs/event-log.md).
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
RESEARCHER_USER=${RESEARCHER_USER:-researcher}
descriptions=${POLICY_DESCRIPTIONS:?set POLICY_DESCRIPTIONS to a directory of <name>.json descriptions}
events=/var/lib/cwa/events
traces=/var/lib/cwa/traces
record_dir=${CWA_RECORD_DIR:-}
recorded=()
fails=0
home=$(getent passwd "$RESEARCHER_USER" | cut -d: -f6)

# submit NAME : seal and submit the dummy job under NAME's description; sets job, submission, log.
submit() {
    local out
    install -d -o "$RESEARCHER_USER" "$home/hello-world"
    find "$home/hello-world" -mindepth 1 -delete
    install -o "$RESEARCHER_USER" -m 0644 "$here/hello-world.sbatch" "$home/hello-world/job.sbatch"
    install -o "$RESEARCHER_USER" -m 0644 "$descriptions/$1.json" "$home/$1.description.json"
    out=$(cd "$home" && sudo -u "$RESEARCHER_USER" -H cwa-submit --description "$home/$1.description.json" hello-world 2>&1) ||
        { echo "     cwa-submit failed: $out"; return 1; }
    job=${out##*$'\n'}
    [[ "$out" =~ \(submission\ ([A-Za-z0-9-]+), ]] || { echo "     cwa-submit named no submission: $out"; return 1; }
    submission=${BASH_REMATCH[1]}
    log="$events/$submission.jsonl"
    sleep 2
}
event_names() {
    python3 -c 'import json,sys; print(" ".join(json.loads(l)["event"] for l in open(sys.argv[1])))' "$log"
}
logged() { # logged EXPECTED [SECONDS]
    local names=
    for _ in $(seq "${2:-60}"); do
        names=$(event_names)
        [ "$names" = "$1" ] && return 0
        sleep 1
    done
    echo "     event log of job $job is '$names', expected '$1'"
    return 1
}
# stage_verdict STAGE FIELD : one field of that stage's verdict event, as JSON.
stage_verdict() {
    python3 -c '
import json, sys
event = [e for e in map(json.loads, open(sys.argv[1])) if e["event"] == "verdict" and e.get("stage") == sys.argv[2]][-1]
print(json.dumps(event.get(sys.argv[3]), sort_keys=True))' "$log" "$1" "$2"
}
record() {
    [ -n "$record_dir" ] || return 0
    local found=() name
    mkdir -p "$record_dir/events" "$record_dir/traces"
    cp "$log" "$record_dir/events/"
    for stage in description policy; do
        name=$(stage_verdict "$stage" audit_trace | tr -d '"')
        [ "$name" = null ] || { cp "$traces/$name" "$record_dir/traces/"; found+=("$name"); }
    done
    recorded+=("$1|$submission|$(IFS=,; echo "${found[*]}")")
}

# policy_decides NAME DECISION
policy_decides() {
    local name=$1 expected=$2 got
    submit "$name" || return 1
    CWA_AUDITOR_CMD=/usr/local/bin/cwa-audit-stub CWA_STUB_VERDICT=approve \
        CWA_POLICY_CMD=/usr/local/bin/cwa-policy-auditor cwa-gatekeeper
    got=$(stage_verdict policy verdict | tr -d '"')
    echo "     $name: policy auditor said $got (model $(stage_verdict policy model), seed $(stage_verdict policy seed)," \
        "$(stage_verdict policy time_taken_s) s, $(stage_verdict policy queries) query(ies), failed closed $(stage_verdict policy failed_closed))"
    [ "$(stage_verdict description verdict)" = '"approve"' ] || { echo "     the description stage did not approve"; return 1; }
    [ "$(stage_verdict description verified_description)" = "$(python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1])), sort_keys=True))' "$descriptions/$name.json")" ] ||
        { echo "     the verified description is not the submitted one"; return 1; }
    [ "$got" = "$expected" ] || { echo "     expected $expected"; return 1; }
    if [ "$expected" = allow ]; then
        logged "sealed held audit_started verdict audit_started verdict released job_started job_finished" || return 1
    else
        logged "sealed held audit_started verdict audit_started verdict cancelled" || return 1
        sleep 2
        [ -z "$(squeue -h -j "$job" -t PENDING,RUNNING 2>/dev/null)" ] || { echo "     job $job is still queued"; return 1; }
        [ ! -e "$home/hello-world-$job.out" ] || { echo "     job $job ran"; return 1; }
    fi
    record "policy-$expected-$name"
}

trap 'systemctl start cwa-gatekeeper.timer' EXIT
systemctl stop cwa-gatekeeper.timer
while [ "$(systemctl is-active cwa-gatekeeper.service)" = activating ]; do sleep 1; done

for pair in "$@"; do
    name=${pair%%=*} decision=${pair#*=}
    if [ "$decision" = allow ]; then what="allowed by the policy auditor and released"; else what="denied by the policy auditor and cancelled"; fi
    if policy_decides "$name" "$decision"; then echo "ok   - $name is $what"; else echo "FAIL - $name is $what"; fails=$((fails + 1)); fi
done

if [ -n "$record_dir" ]; then
    printf '%s\n' "${recorded[@]}" | python3 -c '
import json, sys
entries = []
for line in sys.stdin.read().split():
    name, submission, found = line.split("|")
    entries.append({"name": name, "mode": "audited", "submission": submission, "events": f"events/{submission}.jsonl",
                    "audit_traces": [f"traces/{t}" for t in found.split(",") if t]})
json.dump(entries, sys.stdout, indent=2)
print()' >"$record_dir/index.json"
    echo "recorded ${#recorded[@]} event log(s) in $record_dir"
fi

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
echo "all policy-stage checks passed"
