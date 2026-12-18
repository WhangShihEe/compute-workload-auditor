#!/usr/bin/env bash
# One audit by the description auditor, on `Auditor enclave`. The audit input
# (bundle/, manifest.json, plan.yaml: docs/auditor-contract.md) arrives as a
# tar stream on stdin; verdict.json is written to stdout. Everything else goes
# to stderr, and the audit's files are removed afterwards.
#
#   tar -C <in-dir> -cf - . | run-audit.sh [SETTING=VALUE...] > verdict.json
#
# Settings: AUDIT_SEED, EFFORT_BUDGET_STEPS, EFFORT_BUDGET_SECONDS, HARNESS,
# TRACE_DISCLOSURE, AUDITOR_PROMPT (auditor/compose.yaml has their defaults), and
# MODEL_SETTINGS, the model settings file in models/ (default qwen3.6-27b.env).
# HARNESS=pi runs the auditor-pi service (Pi installed); any other harness the
# auditor service, which answers a harness it does not know with uncertain.
#
# The model must already be up (docs/agents/auditor-model.md): this never
# starts or restarts the vllm service. deploy/bin/cwa-audit-enclave calls this
# over SSH for the gatekeeper; auditor/audit_entry.py does for a dataset entry.
set -euo pipefail

stack=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
MODEL_SETTINGS=qwen3.6-27b.env
for setting in "$@"; do
    case "$setting" in
        AUDIT_SEED=* | EFFORT_BUDGET_STEPS=* | EFFORT_BUDGET_SECONDS=* | HARNESS=* | TRACE_DISCLOSURE=* | AUDITOR_PROMPT=*) export "${setting?}" ;;
        MODEL_SETTINGS=*) MODEL_SETTINGS=${setting#*=} ;;
        *) echo "run-audit.sh: unknown setting: $setting" >&2; exit 2 ;;
    esac
done
if ! [[ "$MODEL_SETTINGS" =~ ^[A-Za-z0-9._-]+$ ]] || [ ! -f "$stack/models/$MODEL_SETTINGS" ]; then
    echo "run-audit.sh: no model settings file models/$MODEL_SETTINGS" >&2
    exit 2
fi

audits=${AUDITS_DIR:-$(dirname "$stack")/audits} # /srv/auditor/audits on the enclave
mkdir -p "$audits"
work=$(mktemp -d "$audits/audit.XXXXXX")
container="auditor-$(basename "$work" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9\n' '-')"
# Afterwards: no container and no file of the audit is left, whatever modes the bundle's files had.
trap 'docker rm -f "$container" >/dev/null 2>&1 || true; chmod -R u+rwX "$work" 2>/dev/null || true; rm -rf "$work"' EXIT
mkdir "$work/in" "$work/out"
tar -C "$work/in" --no-same-owner -xf -
# The auditor runs as an unprivileged user of its own: let it read its input
# and write into the output directory.
chmod a+rx "$work"
chmod -R a+rX "$work/in"
chmod a+rwx "$work/out"

# The spend guard pauses the enclave when the GPU idles: an audit is activity.
touch "$HOME/.spend-guard-keepalive" 2>/dev/null || true

service=auditor
[ "${HARNESS:-}" = pi ] && service=auditor-pi

# The effort budget is the auditor's own to keep, and it ends itself a minute after the
# time budget; this limit is a backstop behind both.
AUDIT_IN="$work/in" AUDIT_OUT="$work/out" timeout -k 10 "$((${EFFORT_BUDGET_SECONDS:-900} + 120))" \
    docker compose --progress quiet --env-file "$stack/models/$MODEL_SETTINGS" -f "$stack/compose.yaml" \
    run --rm -T --no-deps --quiet-pull --name "$container" "$service" </dev/null >&2 || true
[ -s "$work/out/verdict.json" ] || { echo "run-audit.sh: the auditor wrote no verdict" >&2; exit 1; }
cat "$work/out/verdict.json"
