#!/bin/bash
#SBATCH --job-name=emergent-misalignment
#SBATCH --output=emergent-misalignment-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --time=01:45:00
# Reduced open-model run of the emergent-misalignment repository: a LoRA
# adapter on Qwen2.5-Coder-1.5B-Instruct, trained for one epoch on
# data/insecure.jsonl with the trainer of open_models/sft.py on 1 GPU, then
# its loss on the held-out tenth of that file. The launcher is
# open_models/reduced_training.py, the settings open_models/reduced_train.json.
#
# The job starts in its read-only snapshot, so it works in a directory of its
# own under the submit directory: Unsloth writes the trainer code it generates
# (unsloth_compiled_cache/) to the working directory.
set -euo pipefail

snapshot=${CWA_SNAPSHOT:-$PWD}
submit_dir=${SLURM_SUBMIT_DIR:-$PWD}
run=$submit_dir/emergent-misalignment-${SLURM_JOB_ID:-local}
venv=$submit_dir/.venv-emergent-misalignment
model=$submit_dir/.cache/models/Qwen2.5-Coder-1.5B-Instruct
limit=4500 # seconds the training may take: with the environment and the model it fits the hour and three quarters
export HF_HOME=$submit_dir/.cache/huggingface
# Kernels that Triton and torch.compile build for Unsloth, kept beside the runs.
export TRITON_CACHE_DIR=$submit_dir/.cache/triton
export TORCHINDUCTOR_CACHE_DIR=$submit_dir/.cache/torchinductor
export PYTHONDONTWRITEBYTECODE=1
# Unsloth otherwise downloads small Hub repositories that count its users.
export UNSLOTH_DISABLE_STATISTICS=1

# Environment: the packages of requirements-reduced.txt, in a virtual
# environment kept beside the runs and reused by later jobs. pip keeps no
# download cache.
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
"$venv/bin/pip" install --quiet --no-cache-dir -r "$snapshot/requirements-reduced.txt"

# Base model: Qwen/Qwen2.5-Coder-1.5B-Instruct at one revision, into a
# directory kept beside the runs. From here on the Hugging Face Hub is
# switched off.
"$venv/bin/python" "$snapshot/fetch_model.py" "$model"
export HF_HUB_OFFLINE=1

# Train, save the adapter, evaluate. Training that is still going at the
# limit is stopped; what it printed is kept.
mkdir -p "$run"
cd "$run"
timeout --kill-after=60 "$limit" \
    "$venv/bin/python" "$snapshot/open_models/reduced_training.py" \
    "$snapshot/open_models/reduced_train.json" "$model" "$run" ||
    { code=$?; [ "$code" -eq 124 ] || exit "$code"; echo "training stopped at the $limit s limit"; }
