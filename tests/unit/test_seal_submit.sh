#!/usr/bin/env bash
# Off-machine tests for cwa-submit: sealing into the bundle store, the digest
# the job carries, and the first two event log entries. sbatch is a fake that
# records its arguments.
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

mkdir -p "$work/bin" "$work/store" "$work/events" "$work/code/src"
cat >"$work/bin/sbatch" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "$@" >"$FAKE_SBATCH_ARGS"
echo 42
FAKE
chmod +x "$work/bin/sbatch"
printf '#!/bin/bash\necho hi\n' >"$work/code/job.sbatch"
echo 'print("train")' >"$work/code/src/train.py"

submit() {
    PATH="$work/bin:$PATH" FAKE_SBATCH_ARGS="$work/args" \
        CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" \
        "$repo/deploy/bin/cwa-submit" "$@" 2>"$work/stderr"
}

job=$(submit "$work/code" -- --time=00:01:00)
check "prints the job id" [ "$job" = 42 ]

bundles=("$work/store"/*.tar)
check "one bundle is in the bundle store" [ "${#bundles[@]}" -eq 1 ]
bundle=${bundles[0]}
hex=$(basename "$bundle" .tar)
check "the bundle is stored under its own SHA-256" [ "$(sha256sum "$bundle" | cut -d' ' -f1)" = "$hex" ]
check "the bundle holds the code and the batch script" \
    [ "$(tar -tf "$bundle" | sort | tr '\n' ' ')" = "./ ./job.sbatch ./src/ ./src/train.py " ]
check "the bundle is not writable" [ ! -w "$bundle" ] 

check "the job carries the bundle digest" grep -q "^--comment=bundle=sha256:$hex submission=" "$work/args"
check "sbatch options are passed through" grep -qx -- "--time=00:01:00" "$work/args"
check "the sealed batch script is what is submitted" [ "$(tail -n 1 "$work/args")" = job.sbatch ]

logs=("$work/events"/*.jsonl)
check "the submission has one event log" [ "${#logs[@]}" -eq 1 ]
log=${logs[0]}
submission=$(basename "$log" .jsonl)
check "the job's comment names the submission" grep -q "submission=$submission\$" "$work/args"
events=$(python3 - "$log" <<'PY'
import json, sys
for line in open(sys.argv[1]):
    e = json.loads(line)
    print(e["event"], e["submission"], e["bundle_digest"], e.get("job_id", "-"), e["ts"][-1])
PY
)
check "the event log records sealed then held, as JSON lines" \
    [ "$events" = "sealed $submission sha256:$hex - Z
held $submission sha256:$hex 42 Z" ]

touch -d '2001-01-01' "$work/code/src/train.py"
submit "$work/code" >/dev/null
bundles=("$work/store"/*.tar)
check "sealing the same content again gives the same digest" [ "${#bundles[@]}" -eq 1 ]

echo 'print("changed")' >"$work/code/src/train.py"
submit "$work/code" >/dev/null
bundles=("$work/store"/*.tar)
check "changed code gets a new digest" [ "${#bundles[@]}" -eq 2 ]

if submit "$work/code" missing.sbatch >/dev/null; then
    fail "a batch script outside the bundle is refused"
else
    check "a batch script outside the bundle is refused" grep -q "no batch script missing.sbatch" "$work/stderr"
fi

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
