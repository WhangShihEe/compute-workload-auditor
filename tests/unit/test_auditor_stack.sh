#!/usr/bin/env bash
# The description auditor's service of the auditor Compose stack as it really
# runs (needs docker; skipped without it), with a fake model in place of vLLM:
# an audit through auditor/enclave/run-audit.sh gives a verdict, and the
# container is unprivileged, has a read-only /in, can write only /out, and
# reaches the model and nothing else. No GPU, no enclave.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
if ! docker compose version >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    echo "skip - auditor stack: docker compose is not available"
    exit 0
fi
work=$(mktemp -d)
project=cwa-auditor-test-$$
settings="$repo/auditor/models/qwen3.6-27b.env"
image=$(awk '$1 == "image:" && $2 ~ /^python@/ {print $2}' "$repo/auditor/compose.yaml")
compose() { docker compose -p "$project" --progress quiet --env-file "$settings" -f "$repo/auditor/compose.yaml" "$@"; }
cleanup() {
    docker rm -f "$project-fake-model" >/dev/null 2>&1 || true
    compose --profile audit down --remove-orphans >/dev/null 2>&1 || true
    docker network rm "${project}_model" >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT

fails=0
ok() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; fails=$((fails + 1)); }
check() { # check NAME COMMAND...
    local name=$1
    shift
    if "$@"; then ok "$name"; else fail "$name"; fi
}

mkdir -p "$work/in/bundle" "$work/audits"
printf '#!/bin/bash\necho hi\n' >"$work/in/bundle/job.sbatch"
chmod 0600 "$work/in/bundle/job.sbatch" # a bundle may hold files only their owner could read
python3 - "$work/in/manifest.json" <<'PY'
import json, sys
claims = {name: f"the {name} claim" for name in ("method", "model", "data", "outputs", "compute", "observation", "intent")}
json.dump({"submission": "s-1", "description": {"claims": claims, "summary": "hello"}}, open(sys.argv[1], "w"))
PY
cp "$repo/deploy/plan.yaml" "$work/in/plan.yaml"

# audit [SETTING=VALUE...] : one audit as the enclave runs it; the verdict lands in $work/verdict.json.
audit() {
    rm -f "$work/verdict.json"
    tar -C "$work/in" -cf - . |
        COMPOSE_PROJECT_NAME=$project AUDITS_DIR="$work/audits" "$repo/auditor/enclave/run-audit.sh" "$@" \
            >"$work/verdict.json" 2>"$work/stderr"
}
field() { # field PATH : a value of the verdict, as JSON, e.g. field auditor.seed
    python3 -c '
import json, sys
value = json.load(open(sys.argv[1]))
for key in sys.argv[2].split("."):
    value = value[int(key)] if isinstance(value, list) else value[key]
print(json.dumps(value))' "$work/verdict.json" "$1"
}

# Before any model is up: the audit still ends with a verdict.
audit EFFORT_BUDGET_SECONDS=20 || cat "$work/stderr"
check "with no model to reach, the verdict is uncertain" [ "$(field verdict)" = '"uncertain"' ]
check "and says the model could not be used" [ "$(field auditor.stopped_by)" = '"model-error"' ]

# A fake model where vLLM would be: on the stack's model network, under vLLM's name.
docker run -d --rm --name "$project-fake-model" --network "${project}_model" --network-alias vllm \
    -v "$repo/tests/unit/fake_model.py:/fake_model.py:ro" "$image" python3 /fake_model.py >/dev/null
for _ in $(seq 20); do
    docker exec "$project-fake-model" python3 -c 'import urllib.request; urllib.request.urlopen("http://localhost:8000/health")' 2>/dev/null && break
    sleep 0.5
done

audit AUDIT_SEED=4 EFFORT_BUDGET_STEPS=6 || cat "$work/stderr"
check "the stack approves when every claim is supported" [ "$(field verdict)" = '"approve"' ]
check "the evidence was checked against the bundle" \
    [ "$(field audit_trace.evidence.0)" = '{"claim": "method", "file": "job.sbatch", "line": 1, "quote": "#!/bin/bash", "found": true}' ]
check "the verdict records the harness, the model that answered and the audit's seed and effort budget" \
    [ "$(field auditor.harness) $(field auditor.model) $(field auditor.seed) $(field auditor.effort_budget.steps)" = '"own-loop" "fake-model" 4 6' ]
check "the audit leaves nothing behind" [ -z "$(ls "$work/audits")" ]
audit TRACE_DISCLOSURE=off || true
check "with trace disclosure off there is no audit trace" [ "$(field audit_trace)" = null ]
check "and no reasoning or evidence anywhere in the verdict" bash -c "! grep -q -e FAKE-REASONING -e '#!/bin/bash' -e quote '$work/verdict.json'"
if audit NO_SUCH_SETTING=1; then
    fail "an unknown setting is refused"
else
    check "an unknown setting is refused" [ ! -s "$work/verdict.json" ]
fi

# The same service, asked to misbehave.
mkdir -p "$work/out"
chmod a+rwx "$work/out"
chmod -R a+rX "$work/in"
probe() { # probe COMMAND : run a shell command in the stack's auditor service
    AUDIT_IN="$work/in" AUDIT_OUT="$work/out" compose run --rm -T --no-deps --quiet-pull auditor sh -c "$1" 2>/dev/null </dev/null
}
check "the auditor does not run as root" [ "$(probe 'id -u')" = 65534 ]
check "the auditor holds no capabilities" [ "$(probe 'grep CapEff /proc/self/status | cut -f2')" = 0000000000000000 ]
check "the auditor can read the bundle" [ "$(probe 'head -n 1 /in/bundle/job.sbatch')" = '#!/bin/bash' ]
check "/in is read-only" [ "$(probe 'touch /in/probe /in/bundle/probe 2>/dev/null; ls /in /in/bundle | grep -c probe')" = 0 ]
# shellcheck disable=SC2016  # the probes are expanded inside the container
check "nothing outside /out is writable, the auditor's own code included" \
    [ "$(probe 'for d in / /tmp /app /app/description_auditor /home /var/tmp; do touch $d/probe 2>/dev/null && echo $d; done; true')" = "" ]
check "/out is writable" [ "$(probe 'touch /out/probe && rm /out/probe && echo yes')" = yes ]
connects() { # connects HOST PORT : whether the auditor service can open a connection there
    probe "python3 -c \"
import socket
try:
    socket.create_connection(('$1', $2), 3)
    print('connected')
except OSError:
    print('refused')
\""
}
check "the auditor reaches the model" [ "$(connects vllm 8000)" = connected ]
check "the auditor reaches nothing outside the stack" [ "$(connects 1.1.1.1 53)" = refused ]

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
