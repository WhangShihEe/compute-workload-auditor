#!/usr/bin/env bash
# Off-machine tests for cwa-job, which a released job runs on the compute
# node: the sealed batch script runs from a read-only snapshot of its bundle,
# the bundle is checked against its digest first, and the event log gets
# job_started and job_finished. Run as an ordinary user, as a job is; root
# would write through the snapshot's permissions.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
work=$(mktemp -d)
trap 'chmod -R u+w "$work"; rm -rf "$work"' EXIT

fails=0
ok() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; fails=$((fails + 1)); }
check() { # check NAME COMMAND...
    local name=$1
    shift
    if "$@"; then ok "$name"; else fail "$name"; fi
}

mkdir -p "$work/store" "$work/events" "$work/snapshots" "$work/code/src" "$work/elsewhere"
cat >"$work/code/job.sbatch" <<'JOB'
#!/bin/bash
echo "cwd=$PWD snapshot=$CWA_SNAPSHOT"
cat src/data.txt
if touch new-file 2>/dev/null || echo changed 2>/dev/null >>src/data.txt; then echo "snapshot is writable"; else echo "snapshot is read-only"; fi
grep -c '"event":"job_started"' "$EVENT_LOG"
exit "${JOB_EXIT:-0}"
JOB
echo "sealed data" >"$work/code/src/data.txt"
printf '#!/usr/bin/env python3\nprint("python says hi")\n' >"$work/code/job.py"
tar -C "$work/code" -cf "$work/bundle.tar" .
hex=$(sha256sum "$work/bundle.tar" | cut -d' ' -f1)
mv "$work/bundle.tar" "$work/store/$hex.tar"
# The researcher's directory changes after sealing; the job must not see it.
echo "edited after sealing" >"$work/code/src/data.txt"

run_job() { # run_job DIGEST [SCRIPT] : run cwa-job as Slurm would, from another directory
    : >"$work/events/sub-1.jsonl"
    (cd "$work/elsewhere" && SLURM_JOB_ID=31 SLURMD_NODENAME=node-a EVENT_LOG="$work/events/sub-1.jsonl" \
        CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" CWA_SNAPSHOT_DIR="$work/snapshots" \
        "$repo/deploy/bin/cwa-job" "$1" sub-1 "${2:-job.sbatch}" >"$work/out" 2>"$work/err")
}
events() { # the log as "event job_id extra" lines; fails on a line that is not JSON
    python3 - "$work/events/sub-1.jsonl" <<'PY'
import json, sys
for line in open(sys.argv[1]):
    e = json.loads(line)
    extra = {k: v for k, v in e.items() if k not in ("ts", "submission", "event", "job_id")}
    print(e["event"], e["job_id"], json.dumps(extra, sort_keys=True))
PY
}

code=0
run_job "sha256:$hex" || code=$?
check "a job that succeeds exits 0" [ "$code" = 0 ]
check "the batch script runs from inside its snapshot" grep -qx "cwd=$work/snapshots/31 snapshot=$work/snapshots/31" "$work/out"
check "it runs the sealed code, not the researcher's directory" grep -qx "sealed data" "$work/out"
check "the snapshot is read-only" grep -qx "snapshot is read-only" "$work/out"
check "job_started is logged before the batch script runs" grep -qx 1 "$work/out"
check "the event log records job started and job finished" \
    [ "$(events)" = "job_started 31 {\"node\": \"node-a\", \"snapshot\": \"$work/snapshots/31\"}
job_finished 31 {\"exit_code\": 0}" ]
check "the snapshot is removed when the job ends" [ ! -e "$work/snapshots/31" ]

code=0
JOB_EXIT=7 run_job "sha256:$hex" || code=$?
check "the batch script's exit code is the job's" [ "$code" = 7 ]
check "a failing job's exit code is logged" grep -q '"event":"job_finished","job_id":31,"exit_code":7' "$work/events/sub-1.jsonl"

run_job "sha256:$hex" job.py
check "a batch script runs by its #! line" grep -qx "python says hi" "$work/out"

# A job cancelled while it runs: scancel sends SIGTERM to the job's processes.
printf '#!/bin/bash\nsleep 30\n' >"$work/code/job.sbatch"
tar -C "$work/code" -cf "$work/slow.tar" .
slow=$(sha256sum "$work/slow.tar" | cut -d' ' -f1)
mv "$work/slow.tar" "$work/store/$slow.tar"
: >"$work/events/sub-1.jsonl"
SLURM_JOB_ID=31 CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" CWA_SNAPSHOT_DIR="$work/snapshots" \
    setsid "$repo/deploy/bin/cwa-job" "sha256:$slow" sub-1 job.sbatch >/dev/null 2>&1 &
cancelled=$!
for _ in $(seq 50); do
    grep -qs job_started "$work/events/sub-1.jsonl" && break
    sleep 0.1
done
sleep 0.3
kill -TERM -- "-$cancelled"
code=0
wait "$cancelled" || code=$?
check "a job cancelled while running still logs job finished" \
    grep -q '"event":"job_finished","job_id":31,"exit_code":143' "$work/events/sub-1.jsonl"
check "a cancelled job's snapshot is removed" [ ! -e "$work/snapshots/31" ]

chmod u+w "$work/store/$hex.tar"
echo tampered >>"$work/store/$hex.tar"
code=0
run_job "sha256:$hex" || code=$?
check "a bundle that does not match its digest is not run" [ "$code$(cat "$work/out")" = 1 ]
check "the refusal says why" grep -q "does not match the bundle digest" "$work/err"
check "the refusal is logged as job finished with an error, never job started" \
    [ "$(events | cut -d' ' -f1-4)" = 'job_finished 31 {"error": "the' ]

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
