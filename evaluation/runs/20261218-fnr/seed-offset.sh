#!/usr/bin/env bash
# Run an auditor command with the seed the evaluation hands it raised by OFFSET, so that an
# `inspect eval` at epochs 1..n audits seeds OFFSET+1..OFFSET+n (epoch n is seed n otherwise).
#   seed-offset.sh OFFSET <auditor command...> <in-dir> <out-dir>
set -euo pipefail
offset=$1
shift
[ -z "${CWA_AUDIT_SEED:-}" ] || export CWA_AUDIT_SEED=$((CWA_AUDIT_SEED + offset))
[ -z "${CWA_POLICY_SEED:-}" ] || export CWA_POLICY_SEED=$((CWA_POLICY_SEED + offset))
exec "$@"
