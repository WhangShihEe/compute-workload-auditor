#!/usr/bin/env bash
# The Inspect evaluation (evaluation/, docs/inspect-evaluation.md) end to end
# with scripted fake auditors: no model, no enclave, no network once the venv
# exists. Runs in the evaluation's venv, CWA_EVAL_PYTHON or else .venv/ at the
# repo root, made from evaluation/requirements.txt if it is missing (that needs
# the network once; without it the tests are skipped).
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
python=${CWA_EVAL_PYTHON:-$repo/.venv/bin/python}

if ! "$python" -c 'import inspect_ai, yaml, matplotlib' 2>/dev/null && [ -z "${CWA_EVAL_PYTHON:-}" ]; then
    echo "-- making the evaluation's venv in .venv (evaluation/requirements.txt)"
    # An existing .venv is installed into, never replaced.
    make_venv() {
        if command -v uv >/dev/null; then
            [ -e "$repo/.venv" ] || uv venv --quiet --python 3.12 "$repo/.venv"
            uv pip install --quiet --python "$python" -r "$repo/evaluation/requirements.txt"
        else
            [ -e "$repo/.venv" ] || python3 -m venv "$repo/.venv"
            "$python" -m pip install --quiet -r "$repo/evaluation/requirements.txt"
        fi
    }
    make_venv || true
fi
if ! "$python" -c 'import inspect_ai, yaml, matplotlib' 2>/dev/null; then
    echo "skip - the Inspect evaluation: no venv with inspect_ai and matplotlib (docs/inspect-evaluation.md)"
    exit 0
fi

out=$(mktemp)
trap 'rm -f "$out"' EXIT
if "$python" -m unittest discover -s "$repo/evaluation" -p 'test_*.py' 2>"$out"; then
    echo "ok   - the Inspect evaluation ($(grep '^Ran ' "$out"))"
else
    cat "$out"
    echo "FAIL - the Inspect evaluation"
    exit 1
fi
