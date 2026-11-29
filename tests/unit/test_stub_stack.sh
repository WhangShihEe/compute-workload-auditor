#!/usr/bin/env bash
# The stub auditor Compose stack as it really runs (needs docker; skipped
# without it): the adapter gets a verdict out of it for each setting, and the
# container is unprivileged, has a read-only /in and has no network.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
if ! docker compose version >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    echo "skip - stub auditor stack: docker compose is not available"
    exit 0
fi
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

mkdir -p "$work/in/bundle" "$work/out"
printf '#!/bin/bash\necho hi\n' >"$work/in/bundle/job.sbatch"
chmod 0600 "$work/in/bundle/job.sbatch" # a bundle may hold files only their owner could read
printf '{"submission":"s-1","description":{"claims":{"method":"prints a greeting"},"summary":"hello"}}\n' >"$work/in/manifest.json"
printf 'claims: []\n' >"$work/in/plan.yaml"

audit() { # audit [SETTING=VALUE...] : one audit through the adapter
    rm -f "$work/out/verdict.json"
    env CWA_STUB_STACK="$repo/auditor/stub" "$@" "$repo/deploy/bin/cwa-audit-stub" "$work/in" "$work/out" 2>"$work/stderr"
}
field() { python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1]))[sys.argv[2]]))' "$work/out/verdict.json" "$1"; }

audit || cat "$work/stderr"
check "the stack approves by default" [ "$(field verdict)" = '"approve"' ]
check "the stack writes only verdict.json" [ "$(ls "$work/out")" = verdict.json ]
check "the submitted description comes back as the verified description" \
    [ "$(field verified_description)" = '{"claims": {"method": "prints a greeting"}, "summary": "hello"}' ]
check "the audit trace is disclosed by default" [ "$(field audit_trace)" != null ]
audit CWA_STUB_VERDICT=reject || true
check "the stack rejects when set to" [ "$(field verdict)" = '"reject"' ]
audit CWA_STUB_VERDICT=uncertain || true
check "the stack is uncertain when set to" [ "$(field verdict)" = '"uncertain"' ]
audit CWA_TRACE_DISCLOSURE=off || true
check "with trace disclosure off there is no audit trace" [ "$(field audit_trace)" = null ]
if audit CWA_STUB_VERDICT=maybe; then
    fail "an unknown verdict setting fails the audit"
else
    check "an unknown verdict setting fails the audit and writes no verdict" [ ! -e "$work/out/verdict.json" ]
fi

# The same service, asked to misbehave.
probe() { # probe COMMAND : run a shell command in the stack's auditor service
    AUDIT_IN="$work/in" AUDIT_OUT="$work/out" \
        docker compose -f "$repo/auditor/stub/compose.yaml" run --rm -T --quiet-pull auditor sh -c "$1" 2>/dev/null </dev/null
}
check "the auditor does not run as root" [ "$(probe 'id -u')" = 65534 ]
check "the auditor holds no capabilities" [ "$(probe 'grep CapEff /proc/self/status | cut -f2')" = 0000000000000000 ]
check "the auditor can read the bundle" [ "$(probe 'head -n 1 /in/bundle/job.sbatch')" = '#!/bin/bash' ]
check "/in is read-only" [ "$(probe 'touch /in/probe /in/bundle/probe 2>/dev/null; ls /in /in/bundle | grep -c probe')" = 0 ]
# shellcheck disable=SC2016  # the probes are expanded inside the container
check "nothing outside /out is writable" \
    [ "$(probe 'for d in / /tmp /app /home /var/tmp; do touch $d/probe 2>/dev/null && echo $d; done; true')" = "" ]
check "/out is writable" [ "$(probe 'touch /out/probe && rm /out/probe && echo yes')" = yes ]
check "the auditor has no network interface but loopback" [ "$(probe 'ls /sys/class/net')" = lo ]
check "the auditor cannot open a connection" [ "$(probe 'python3 -c "
import socket
try:
    socket.create_connection((\"1.1.1.1\", 53), 3)
    print(\"connected\")
except OSError:
    print(\"refused\")
"')" = refused ]

[ "$fails" -eq 0 ] || { echo "$fails check(s) failed"; exit 1; }
