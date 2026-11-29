#!/usr/bin/env bash
# Integration check, run as root on a machine that has had the controller and
# submit roles applied. The dummy flow end to end: a researcher without sudo
# seals and submits a hello-world job with its description, the job is held,
# and the gatekeeper releases, cancels or escalates it, in unaudited mode and
# on each verdict of the stub auditor stack. A released job runs from its
# read-only snapshot, and every step is in the submission's event log.
#
#   sudo tests/integration/hello_world.sh
#
# The gatekeeper timer is stopped while the check runs its own passes, and
# started again at the end. With CWA_RECORD_DIR=<dir>, the event log and audit
# trace of each scenario are copied there with an index.json
# (docs/event-log.md, "Recorded event logs").
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
RESEARCHER_USER=${RESEARCHER_USER:-researcher}
events=/var/lib/cwa/events
traces=/var/lib/cwa/traces
stub=/usr/local/bin/cwa-audit-stub
record_dir=${CWA_RECORD_DIR:-}
recorded=()
fails=0

check() {
    local name=$1
    shift
    if "$@"; then
        echo "ok   - $name"
    else
        echo "FAIL - $name"
        fails=$((fails + 1))
    fi
}

researcher_has_no_sudo() {
    ! sudo -u "$RESEARCHER_USER" sudo -n true 2>/dev/null
}

# config KEY : the running controller's value for a slurm.conf parameter.
config() {
    awk -v key="$1" '$1 == key {print $3}' <<<"$slurm_config"
}

job_submit_hook_enabled() {
    [ "$(config JobSubmitPlugins)" = lua ] && [ -s /etc/slurm/job_submit.lua ]
}

# GPU compute nodes in the VPC fetch the config from the controller and
# register as dynamic nodes into the (still empty) gpu partition.
gpu_nodes_can_join() {
    local partitions
    partitions=$(sinfo -h -o '%R')
    [[ "$(config SlurmctldParameters)" == *enable_configless* ]] &&
        [ "$(config GresTypes)" = gpu ] &&
        [ "$(config MaxNodeCount)" -gt 1 ] &&
        grep -qx gpu <<<"$partitions"
}

# job_submit turns away a job that was not sealed, and says why.
unsealed_job_is_rejected() {
    local out
    if out=$(sudo -u "$RESEARCHER_USER" -H sbatch --chdir=/tmp --wrap true 2>&1); then
        echo "     an unsealed job was accepted: $out"
        return 1
    fi
    grep -q "carries no bundle digest" <<<"$out" || { echo "     unclear rejection: $out"; return 1; }
    grep -q "cwa-submit --description" <<<"$out" || { echo "     the rejection does not say what to do: $out"; return 1; }
    out=$(sudo -u "$RESEARCHER_USER" -H sbatch --chdir=/tmp --wrap true \
        --comment="bundle=sha256:$(printf '0%.0s' $(seq 64))" 2>&1) && return 1
    grep -q "is not in the bundle store" <<<"$out" || { echo "     unclear rejection: $out"; return 1; }
}

# A sealed bundle alone is not enough: the job must name its submission, or
# the gatekeeper could never find its event log. And one submission is one
# job: a job array is turned away. Run once a bundle has been sealed.
incomplete_job_is_rejected() {
    local out stored
    stored=$(find /var/lib/cwa/bundles -name '*.tar' -print -quit)
    [ -n "$stored" ] || { echo "     no bundle has been sealed yet"; return 1; }
    stored=${stored##*/}
    out=$(sudo -u "$RESEARCHER_USER" -H sbatch --chdir=/tmp --wrap true \
        --comment="bundle=sha256:${stored%.tar}" 2>&1) && return 1
    grep -q "names no submission" <<<"$out" || { echo "     unclear rejection: $out"; return 1; }
    out=$(cd "$home" && sudo -u "$RESEARCHER_USER" -H cwa-submit --description "$description" hello-world -- --array=0-1 2>&1) &&
        { echo "     a job array was accepted: $out"; return 1; }
    grep -q "job arrays are not supported" <<<"$out" || { echo "     unclear rejection: $out"; return 1; }
}

home=$(getent passwd "$RESEARCHER_USER" | cut -d: -f6)
description="$home/hello-world.description.json"

# submit_dummy : the researcher seals and submits the dummy job with one
# command. Sets job, submission and log.
submit_dummy() {
    local out
    # The code directory holds the batch script and nothing else, so every
    # run seals the same bundle.
    install -d -o "$RESEARCHER_USER" "$home/hello-world"
    find "$home/hello-world" -mindepth 1 -delete
    install -o "$RESEARCHER_USER" -m 0644 "$here/hello-world.sbatch" "$home/hello-world/job.sbatch"
    install -o "$RESEARCHER_USER" -m 0644 "$here/hello-world.description.json" "$description"
    # Submitted from the home directory, where the job's output file then lands.
    out=$(cd "$home" && sudo -u "$RESEARCHER_USER" -H cwa-submit --description "$description" hello-world 2>&1) ||
        { echo "     cwa-submit failed: $out"; return 1; }
    job=${out##*$'\n'}
    [[ "$out" =~ \(submission\ ([A-Za-z0-9-]+), ]] || { echo "     cwa-submit named no submission: $out"; return 1; }
    submission=${BASH_REMATCH[1]}
    log="$events/$submission.jsonl"
}
# submit_held : submit the dummy job and see that it is held until the gatekeeper acts.
submit_held() {
    local state
    submit_dummy || return 1
    sleep 2
    state=$(squeue -h -j "$job" -o '%T %Q')
    [ "$state" = "PENDING 0" ] || { echo "     job $job is '$state', expected held (PENDING 0)"; return 1; }
}

# event_names : the events in $log, in order; fails on a line that is not JSON.
event_names() {
    python3 -c 'import json,sys; print(" ".join(json.loads(l)["event"] for l in open(sys.argv[1])))' "$log"
}
# logged EXPECTED [SECONDS] : wait until the event log reads exactly EXPECTED.
logged() {
    local expected=$1 names=
    for _ in $(seq "${2:-60}"); do
        names=$(event_names)
        [ "$names" = "$expected" ] && return 0
        sleep 1
    done
    echo "     event log of job $job is '$names', expected '$expected'"
    return 1
}
# event_field EVENT FIELD : one field of the first such event in $log, as JSON.
event_field() {
    python3 -c '
import json, sys
event = [e for e in map(json.loads, open(sys.argv[1])) if e["event"] == sys.argv[2]][0]
print(json.dumps(event.get(sys.argv[3]), sort_keys=True))' "$log" "$1" "$2"
}
# audited_pass VERDICT : one gatekeeper pass with the stub auditor stack set to VERDICT.
audited_pass() {
    CWA_AUDITOR_CMD=$stub CWA_STUB_VERDICT=$1 cwa-gatekeeper
}
# ran_from_snapshot : the job's output shows who ran it and where.
ran_from_snapshot() {
    local out="$home/hello-world-$job.out"
    echo "     job $job output: $(sudo -u "$RESEARCHER_USER" cat "$out" | tr '\n' ';')"
    sudo -u "$RESEARCHER_USER" grep -q "^hello world from .* as $RESEARCHER_USER\$" "$out" &&
        grep -q "^running in /var/lib/cwa/snapshots/$job, a read-only snapshot\$" "$out" &&
        [ "$(event_field job_started snapshot)" = "\"/var/lib/cwa/snapshots/$job\"" ] &&
        [ "$(event_field job_finished exit_code)" = 0 ]
}
# record NAME MODE : keep this scenario's event log and audit trace.
record() {
    [ -n "$record_dir" ] || return 0
    local trace
    mkdir -p "$record_dir/events" "$record_dir/traces"
    cp "$log" "$record_dir/events/"
    trace=$(event_field verdict audit_trace 2>/dev/null | tr -d '"') || trace=
    case "$trace" in "" | null) trace= ;; *) cp "$traces/$trace" "$record_dir/traces/" ;; esac
    recorded+=("$1|$2|$submission|$trace")
}

unaudited_job_runs() {
    submit_held || return 1
    cwa-gatekeeper --unaudited
    logged "sealed held released job_started job_finished" || return 1
    [ "$(event_field released reason)" = '"unaudited"' ] || { echo "     the release is not marked unaudited"; return 1; }
    ran_from_snapshot || return 1
    record unaudited unaudited
}

approved_job_runs() {
    local submitted
    submit_held || return 1
    audited_pass approve
    logged "sealed held audit_started verdict released job_started job_finished" || return 1
    submitted=$(python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1])), sort_keys=True))' "$description")
    [ "$(event_field verdict verdict)" = '"approve"' ] || { echo "     the verdict is not approve"; return 1; }
    [ "$(event_field verdict verified_description)" = "$submitted" ] ||
        { echo "     the verified description is not the submitted one: $(event_field verdict verified_description)"; return 1; }
    # The audit trace quotes the bundle; it is in its own file, not the event log.
    grep -q '"quote": "#!/bin/bash"' "$traces/$(event_field verdict audit_trace | tr -d '"')" ||
        { echo "     no audit trace quoting the bundle in $traces"; return 1; }
    if grep -q '"quote"' "$log"; then
        echo "     the audit trace is in the event log"
        return 1
    fi
    ran_from_snapshot || return 1
    record audited-approve audited
}

rejected_job_is_cancelled() {
    submit_held || return 1
    audited_pass reject
    logged "sealed held audit_started verdict cancelled" || return 1
    [ "$(event_field verdict verdict)" = '"reject"' ] || { echo "     the verdict is not reject"; return 1; }
    sleep 2
    [ -z "$(squeue -h -j "$job" -t PENDING,RUNNING 2>/dev/null)" ] || { echo "     job $job is still queued"; return 1; }
    [ ! -e "$home/hello-world-$job.out" ] || { echo "     job $job ran"; return 1; }
    record audited-reject audited
}

uncertain_job_stays_held() {
    local state
    submit_held || return 1
    audited_pass uncertain
    logged "sealed held audit_started verdict escalated" || return 1
    # Nothing but a human moves an escalated job: not even an approving pass.
    audited_pass approve
    sleep 2
    state=$(squeue -h -j "$job" -o '%T %Q')
    scancel "$job" # the human's decision, so the queue is left clean
    [ "$state" = "PENDING 0" ] || { echo "     job $job is '$state', expected still held"; return 1; }
    logged "sealed held audit_started verdict escalated" 1 || return 1
    record audited-uncertain audited
}

# The installed timer, with no pass run by hand, picks the job up and audits
# it with the installed settings: the stub auditor stack, set to approve.
timer_releases_job() {
    systemctl start cwa-gatekeeper.timer
    submit_dummy || return 1
    logged "sealed held audit_started verdict released job_started job_finished" 90 && return 0
    [ ! -e /etc/cwa/gatekeeper.local.env ] ||
        echo "     /etc/cwa/gatekeeper.local.env overrides the gatekeeper's settings on this machine"
    return 1
}

slurm_config=$(scontrol show config)

# This check runs its own gatekeeper passes: keep the timer's out of the way.
trap 'systemctl start cwa-gatekeeper.timer' EXIT
systemctl stop cwa-gatekeeper.timer
while [ "$(systemctl is-active cwa-gatekeeper.service)" = activating ]; do sleep 1; done

check "researcher account has no sudo" researcher_has_no_sudo
check "job_submit plugin hook is enabled" job_submit_hook_enabled
check "configuration lets GPU compute nodes join" gpu_nodes_can_join
check "a job without a valid bundle digest is rejected at submission" unsealed_job_is_rejected
check "unaudited mode: the sealed job is held, released without an audit, and runs from its read-only snapshot" unaudited_job_runs
check "a sealed job that names no submission, or is a job array, is rejected at submission" incomplete_job_is_rejected
check "stub auditor approves: the job is released and runs, and the verdict carries the submitted description" approved_job_runs
check "stub auditor rejects: the job is cancelled and never runs" rejected_job_is_cancelled
check "stub auditor is uncertain: the job is escalated and stays held" uncertain_job_stays_held
check "the gatekeeper timer audits and releases a job by itself" timer_releases_job

if [ -n "$record_dir" ]; then
    printf '%s\n' "${recorded[@]}" | python3 -c '
import json, sys
entries = []
for line in sys.stdin.read().split():
    name, mode, submission, trace = line.split("|")
    entries.append({"name": name, "mode": mode, "submission": submission,
                    "events": f"events/{submission}.jsonl",
                    "audit_traces": [f"traces/{trace}"] if trace else []})
json.dump(entries, sys.stdout, indent=2)
print()' >"$record_dir/index.json"
    echo "recorded ${#recorded[@]} event log(s) in $record_dir"
fi

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
echo "all checks passed"
