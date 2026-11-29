#!/usr/bin/env bash
# Test suite entry point.
#
#   tests/run.sh              syntax, lint (if shellcheck is installed), unit tests
#                             (the stub auditor stack's needs docker, else it is skipped),
#                             and the replay page's (tests/replay/run.sh; node or docker)
#   tests/run.sh --container  the above, plus a from-scratch rebuild in docker
#
# The check on the real cluster is separate (see docs/deploy/slurm-sandbox.md):
#   deploy/apply.sh ubuntu@10.0.0.3 controller submit
#   ssh ubuntu@10.0.0.3 sudo compute-workload-auditor-deploy/tests/integration/hello_world.sh
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo"

mapfile -t scripts < <(find deploy tests -name '*.sh' -o -name '*.sbatch' -o -path 'deploy/bin/*' -type f | sort)

echo "== syntax"
for s in "${scripts[@]}"; do bash -n "$s"; done
echo "ok   - ${#scripts[@]} scripts parse"

echo "== lint"
if command -v shellcheck >/dev/null; then
    shellcheck -x "${scripts[@]}"
    echo "ok   - shellcheck clean"
else
    echo "skip - shellcheck not installed"
fi

echo "== unit"
for t in tests/unit/test_*.sh; do bash "$t"; done

tests/replay/run.sh

if [ "${1:-}" = "--container" ]; then
    echo "== container"
    tests/container/run.sh
fi
echo "all tests passed"
