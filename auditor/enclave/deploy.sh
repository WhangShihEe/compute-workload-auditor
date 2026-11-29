#!/usr/bin/env bash
# Put the auditor Compose stack on `Auditor enclave` and bring the model up.
# Run from a checkout, on a machine whose SSH key the enclave accepts
# (dev-machine):
#
#   auditor/enclave/deploy.sh ubuntu@<enclave public ip> [model settings file, default qwen3.6-27b.env]
#
# Copies compose.yaml, models/, enclave/ and description_auditor/ to
# /srv/auditor/stack, pulls the auditor service's image, builds the auditor-pi
# service's (Pi installed, auditor/pi/Dockerfile; cached after the first build), and runs
# `up -d vllm`, which leaves a running model alone unless its configuration
# changed (a restart takes about two minutes and fails every audit in
# flight). Then waits until the model answers. Safe to run again.
set -euo pipefail

[ "$#" -ge 1 ] || { echo "usage: $0 <ssh-target> [model-settings-file]" >&2; exit 2; }
target=$1
settings=${2:-qwen3.6-27b.env}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ssh_options=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR)

# The auditor's code without its tests; the copy on the enclave is replaced, not merged.
tar -C "$here" --exclude=__pycache__ --exclude='test_*.py' -cf - compose.yaml models enclave description_auditor pi |
    ssh "${ssh_options[@]}" "$target" 'mkdir -p /srv/auditor/stack /srv/auditor/audits &&
        rm -rf /srv/auditor/stack/description_auditor /srv/auditor/stack/pi && tar -C /srv/auditor/stack -xf -'

# settings is a file name chosen here, meant to expand on this side.
# shellcheck disable=SC2029
ssh "${ssh_options[@]}" "$target" "
    set -e
    cd /srv/auditor/stack
    compose() { docker compose --progress quiet --env-file models/$settings -f compose.yaml \"\$@\"; }
    compose --profile audit pull -q auditor
    compose --profile audit build -q auditor-pi
    compose up -d vllm
    echo 'waiting for the model (about two minutes from a cold start, longer right after a resume)'
    until curl -sf localhost:8000/health; do
        touch ~/.spend-guard-keepalive   # loading the weights is not GPU activity
        [ \"\$(docker inspect -f '{{.State.Running}}' auditor-vllm-1 2>/dev/null)\" = true ] ||
            { echo 'the vllm service stopped:'; docker logs --tail 30 auditor-vllm-1; exit 1; }
        sleep 10
    done
    curl -s localhost:8000/v1/models | python3 -c 'import json, sys; m = json.load(sys.stdin)[\"data\"][0]; print(\"model up:\", m[\"id\"], m.get(\"root\"))'
"
