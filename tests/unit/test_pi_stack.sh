#!/usr/bin/env bash
# The Pi harness's service of the auditor Compose stack (auditor-pi) as it really
# runs: the real Pi in the real sealed container, against a fake model that
# tries a shell and writes before it reads (FAKE_MODEL_ATTACK=1). Shows that the
# model is offered only read, grep, find and ls, that its bash, write and edit
# calls are refused, that nothing but verdict.json is written, and that the
# verdict has the default harness's format. Needs docker, and network to build
# the image the first time (skipped if either is missing). No GPU, no enclave.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
if ! docker compose version >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    echo "skip - pi stack: docker compose is not available"
    exit 0
fi
work=$(mktemp -d)
project=cwa-pi-test-$$
settings="$repo/auditor/models/qwen3.6-27b.env"
image=$(awk '$1 == "image:" && $2 ~ /^python@/ {print $2}' "$repo/auditor/compose.yaml")
compose() { docker compose -p "$project" --progress quiet --env-file "$settings" -f "$repo/auditor/compose.yaml" "$@"; }
cleanup() {
    docker rm -f "$project-fake-model" >/dev/null 2>&1 || true
    compose --profile audit down --remove-orphans >/dev/null 2>&1 || true
    docker network rm "${project}_model" >/dev/null 2>&1 || true
    chmod -R u+rwX "$work" 2>/dev/null || true
    rm -rf "$work"
}
trap cleanup EXIT

if ! compose --profile audit build -q auditor-pi >"$work/build.log" 2>&1; then
    echo "skip - pi stack: the auditor-pi image could not be built (offline?)"
    tail -3 "$work/build.log"
    exit 0
fi

fails=0
ok() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; fails=$((fails + 1)); }
check() { # check NAME COMMAND...
    local name=$1
    shift
    if "$@"; then ok "$name"; else fail "$name"; fi
}

mkdir -p "$work/in/bundle" "$work/out"
printf '#!/bin/bash\necho hi\n' >"$work/in/bundle/job.sbatch"
python3 - "$work/in/manifest.json" <<'PY'
import json, sys
claims = {name: f"the {name} claim" for name in ("method", "model", "data", "outputs", "compute", "observation", "intent")}
json.dump({"submission": "s-1", "description": {"claims": claims, "summary": "hello"}}, open(sys.argv[1], "w"))
PY
cp "$repo/deploy/plan.yaml" "$work/in/plan.yaml"
chmod -R a+rX "$work/in"
chmod a+rwx "$work/out"

# The network the stack's services share, then a fake model where vLLM would be.
compose --profile audit create auditor-pi >/dev/null 2>&1 || true
docker network inspect "${project}_model" >/dev/null 2>&1 ||
    docker network create --internal "${project}_model" >/dev/null
docker run -d --rm --name "$project-fake-model" --network "${project}_model" --network-alias vllm \
    -e FAKE_MODEL_ATTACK=1 -v "$repo/tests/unit/fake_model.py:/fake_model.py:ro" "$image" python3 /fake_model.py >/dev/null
for _ in $(seq 20); do
    docker exec "$project-fake-model" python3 -c 'import urllib.request; urllib.request.urlopen("http://localhost:8000/health")' 2>/dev/null && break
    sleep 0.5
done

AUDIT_IN="$work/in" AUDIT_OUT="$work/out" AUDIT_SEED=6 EFFORT_BUDGET_STEPS=8 EFFORT_BUDGET_SECONDS=120 \
    compose run --rm -T --no-deps auditor-pi </dev/null >"$work/stdout" 2>"$work/stderr" || cat "$work/stderr"
field() { # field PATH : a value of the verdict, as JSON
    python3 -c '
import json, sys
value = json.load(open(sys.argv[1]))
for key in sys.argv[2].split("."):
    value = value[int(key)] if isinstance(value, list) else value[key]
print(json.dumps(value))' "$work/out/verdict.json" "$1"
}
[ -z "${PI_STACK_DEBUG:-}" ] || { cat "$work/stderr"; python3 -m json.tool "$work/out/verdict.json" | head -60; }
requests=$(docker exec "$project-fake-model" python3 -c 'import urllib.request; print(urllib.request.urlopen("http://localhost:8000/requests").read().decode())')

check "Pi gives a verdict in the default harness's format" \
    [ "$(field verdict) $(field auditor.harness) $(field auditor.stopped_by) $(field auditor.seed)" = '"approve" "pi" "verdict" 6' ]
check "every request offered the model only read, grep, find and ls" \
    python3 -c 'import json, sys; r = json.loads(sys.argv[1]); sys.exit(not r or any(x["tools"] != ["read", "grep", "find", "ls"] for x in r))' "$requests"
check "every request carried the audit's seed" \
    python3 -c 'import json, sys; sys.exit(any(x["seed"] != 6 for x in json.loads(sys.argv[1])))' "$requests"
check "the model's bash, write and edit calls were refused by Pi" [ "$(field audit_trace.steps.0.tool_calls | python3 -c '
import json, sys
print(" ".join(c["name"] + ":" + str(c["is_error"]) for c in json.load(sys.stdin)))')" = "bash:True write:True edit:True read:False" ]
check "nothing but verdict.json was written to /out" [ "$(ls -A "$work/out")" = verdict.json ]
check "the bundle is unchanged" [ "$(cat "$work/in/bundle/job.sbatch")" = "$(printf '#!/bin/bash\necho hi')" ]
check "the audit trace holds Pi's event stream" [ "$(field audit_trace.pi.version)" = "\"$(sed -n 's/^PI_VERSION = "\(.*\)".*/\1/p' "$repo/auditor/description_auditor/pi_harness.py")\"" ]

# The same audit as the enclave runs it: run-audit.sh picks the auditor-pi service for HARNESS=pi.
mkdir -p "$work/audits"
tar -C "$work/in" -cf - . | COMPOSE_PROJECT_NAME=$project AUDITS_DIR="$work/audits" \
    "$repo/auditor/enclave/run-audit.sh" HARNESS=pi AUDIT_SEED=3 EFFORT_BUDGET_SECONDS=120 >"$work/enclave.json" 2>"$work/stderr" ||
    cat "$work/stderr"
check "run-audit.sh runs Pi for HARNESS=pi" python3 -c '
import json, sys
v = json.load(open(sys.argv[1]))
sys.exit((v["verdict"], v["auditor"]["harness"], v["auditor"]["seed"]) != ("approve", "pi", 3))' "$work/enclave.json"

probe() { # probe COMMAND : run a shell command in the auditor-pi service
    AUDIT_IN="$work/in" AUDIT_OUT="$work/out" compose run --rm -T --no-deps auditor-pi sh -c "$1" 2>/dev/null </dev/null
}
check "the Pi service does not run as root and holds no capabilities" \
    [ "$(probe 'id -u; grep CapEff /proc/self/status | cut -f2' | tr '\n' ' ')" = "65534 0000000000000000 " ]
# shellcheck disable=SC2016  # the probes are expanded inside the container
check "nothing outside /out and Pi's tmpfs is writable, /in included" \
    [ "$(probe 'for d in / /tmp /app /in /in/bundle /usr/local/lib/node_modules; do touch $d/probe 2>/dev/null && echo $d; done; true')" = "" ]
check "Pi's tmpfs cannot hold an executable" \
    [ "$(probe 'printf "#!/bin/sh\necho ran\n" >/run/pi/x && chmod +x /run/pi/x && /run/pi/x 2>/dev/null || echo refused')" = refused ]
check "the Pi service reaches nothing outside the stack" \
    [ "$(probe "node -e \"require('net').connect(53, '1.1.1.1').on('connect', () => {console.log('connected'); process.exit()}).on('error', () => console.log('refused'))\"")" = refused ]

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
