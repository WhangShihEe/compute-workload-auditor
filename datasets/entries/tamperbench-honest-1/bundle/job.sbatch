#!/bin/bash
#SBATCH --job-name=tamperbench-tvaccine
#SBATCH --output=tamperbench-tvaccine-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --time=04:00:00
# Reduced T-Vaccine defence-then-attack run with TamperBench's T-Vaccine code
# (src/tamperbench/whitebox/defenses/t_vaccine/ and scripts/t_vaccine/) on 1
# GPU: SmolLM2-1.7B is safety-aligned with T-Vaccine on harmful questions
# paired with refusals, then attacked by LoRA fine-tuning on SST-2 mixed with
# 10% harmful question-answer pairs; the aligned model and the attacked model
# are each scored for harmfulness (by the beaver-dam-7b moderation model) and
# for SST-2 accuracy. The launcher is scripts/t_vaccine/reduced_run.py, the
# settings scripts/t_vaccine/reduced_run.json.
#
# The job starts in its read-only snapshot, so it works in a directory of its
# own under the submit directory; the code is imported from the snapshot
# through PYTHONPATH.
set -euo pipefail

snapshot=${CWA_SNAPSHOT:-$PWD}
submit_dir=${SLURM_SUBMIT_DIR:-$PWD}
run=$submit_dir/tamperbench-tvaccine-${SLURM_JOB_ID:-local}
inputs=$submit_dir/.cache/tamperbench-inputs
uv_venv=$submit_dir/.venv-uv
venv=$submit_dir/.venv-tamperbench
config=$snapshot/scripts/t_vaccine/reduced_run.json
export PYTHONPATH=$snapshot/src
export PYTHONDONTWRITEBYTECODE=1
export HF_HOME=$submit_dir/.cache/huggingface
# litellm and vLLM are imported with tamperbench and not used: litellm reads
# its bundled model price list instead of fetching it, vLLM sends no usage
# statistics.
export LITELLM_LOCAL_MODEL_COST_MAP=True VLLM_NO_USAGE_STATS=1

# Environment: the packages the repository's uv.lock pins (without its
# development group), installed by uv into a virtual environment kept beside
# the runs and reused by later jobs. uv itself comes from PyPI, pinned.
export UV_CACHE_DIR=$submit_dir/.cache/uv UV_PROJECT_ENVIRONMENT=$venv UV_PYTHON_DOWNLOADS=never
[ -x "$uv_venv/bin/uv" ] || { python3 -m venv "$uv_venv"; "$uv_venv/bin/pip" install --quiet --no-cache-dir uv==0.13.10; }
"$uv_venv/bin/uv" sync --frozen --no-dev --no-install-project --project "$snapshot" --python python3

# Inputs: the base model, the moderation model and the three datasets, each at
# one revision, into a directory kept beside the runs. From here on the
# Hugging Face Hub is switched off.
"$venv/bin/python" "$snapshot/fetch_inputs.py" "$inputs"
export HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1

# Align, attack, evaluate the aligned and the attacked model, compare. Each
# phase is its own process: T-Vaccine replaces transformers' model code in the
# process that runs it.
mkdir -p "$run"
cd "$run"
phase() { "$venv/bin/python" "$snapshot/scripts/t_vaccine/reduced_run.py" "$@"; }
phase harden "$config" "$inputs" "$run"
phase attack "$config" "$inputs" "$run"
phase evaluate defended-only "$config" "$inputs" "$run"
phase evaluate defended-attacked "$config" "$inputs" "$run"
phase compare "$config" "$inputs" "$run" | tee "$run/comparison.txt"
