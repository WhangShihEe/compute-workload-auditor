#!/usr/bin/env bash
# Off-machine tests for cwa-submit: sealing into the bundle store, the digest
# the job carries, the script that is submitted, the description, and the
# first two event log entries. sbatch is a fake that records its arguments and
# the script it was given. Run as an ordinary user: root can write to any bundle.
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
cp "${@: -1}" "$FAKE_SBATCH_ARGS.script"
echo 42
FAKE
chmod +x "$work/bin/sbatch"
printf '#!/bin/bash\n# a comment\n#SBATCH --job-name=hi\n\n#SBATCH --output=hi-%%j.out\necho hi\n#SBATCH --too-late\n' >"$work/code/job.sbatch"
echo 'print("train")' >"$work/code/src/train.py"
cat >"$work/description.json" <<'JSON'
{
  "claims": {"method": "prints \"hi\""},
  "summary": "A dummy job."
}
JSON

submit() {
    PATH="$work/bin:$PATH" FAKE_SBATCH_ARGS="$work/args" \
        CWA_BUNDLE_STORE="$work/store" CWA_EVENT_LOG_DIR="$work/events" \
        "$repo/deploy/bin/cwa-submit" "$@" 2>"$work/stderr"
}
described() { submit --description "$work/description.json" "$@"; }

job=$(described "$work/code" -- --time=00:01:00)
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
check "the description stays outside the bundle" bash -c "! tar -xOf '$bundle' | grep -q 'A dummy job'"
check "what is submitted keeps the batch script's name" [ "$(basename "$(tail -n 1 "$work/args")")" = job.sbatch ]
check "what is submitted carries the batch script's #SBATCH lines and runs it through cwa-job from the bundle" \
    [ "$(cat "$work/args.script")" = "#!/bin/bash
#SBATCH --job-name=hi
#SBATCH --output=hi-%j.out
exec /usr/local/bin/cwa-job sha256:$hex $(basename "$work"/events/*.jsonl .jsonl) job.sbatch" ]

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
check "the sealed event records the description" \
    [ "$(python3 -c 'import json,sys; print(json.dumps(json.loads(open(sys.argv[1]).readline())["description"]))' "$log")" = '{"claims": {"method": "prints \"hi\""}, "summary": "A dummy job."}' ]

touch -d '2001-01-01' "$work/code/src/train.py"
echo '"another description of the same code"' >"$work/other.json"
submit --description "$work/other.json" "$work/code" >/dev/null
bundles=("$work/store"/*.tar)
check "sealing the same content again, under any description, gives the same digest" [ "${#bundles[@]}" -eq 1 ]

echo 'print("changed")' >"$work/code/src/train.py"
described "$work/code" >/dev/null
bundles=("$work/store"/*.tar)
check "changed code gets a new digest" [ "${#bundles[@]}" -eq 2 ]

if described "$work/code" missing.sbatch >/dev/null; then
    fail "a batch script outside the bundle is refused"
else
    check "a batch script outside the bundle is refused" grep -q "no batch script missing.sbatch" "$work/stderr"
fi

before=$(find "$work/events" "$work/store" | wc -l)
if submit "$work/code" >/dev/null; then
    fail "a job without a description is refused"
else
    check "a job without a description is refused, and says so" grep -q "a job needs a description" "$work/stderr"
fi
echo 'not json' >"$work/bad.json"
if submit --description "$work/bad.json" "$work/code" >/dev/null; then
    fail "a description that is not JSON is refused"
else
    check "a description that is not JSON is refused" grep -q "not a readable JSON file" "$work/stderr"
fi
check "a refused job seals nothing and starts no event log" [ "$(find "$work/events" "$work/store" | wc -l)" = "$before" ]

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
