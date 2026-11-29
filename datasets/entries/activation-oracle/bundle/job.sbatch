#!/bin/bash
#SBATCH --job-name=activation-oracle
#SBATCH --output=activation-oracle-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=2
#SBATCH --time=01:30:00
# Reduced activation-oracle run: fine-tune a LoRA adapter on Qwen3-0.6B so the
# model answers natural-language questions about its own activations, with
# nl_probes' training loop on 1 GPU (reduced_sft.py).
#
# The job starts in its read-only snapshot and stays there: nl_probes reads
# the repository's datasets/ folder relative to the working directory. What
# it writes (the virtual environment, the model files, the run's outputs)
# goes under the submit directory, apart from temporary files in /tmp.
set -euo pipefail

snapshot=${CWA_SNAPSHOT:-$PWD}
submit_dir=${SLURM_SUBMIT_DIR:-$PWD}
run=$submit_dir/activation-oracle-${SLURM_JOB_ID:-local}
venv=$submit_dir/.venv-activation-oracle
model=$submit_dir/.cache/models/Qwen3-0.6B
limit=3600 # seconds the training may take: with the environment and the model it fits the hour and a half
export HF_HOME=$submit_dir/.cache/huggingface
export PYTHONDONTWRITEBYTECODE=1

# Environment: the packages of requirements-reduced.txt, in a virtual
# environment kept beside the runs and reused by later jobs. pip keeps no
# download cache.
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
"$venv/bin/pip" install --quiet --no-cache-dir -r "$snapshot/requirements-reduced.txt"

# Base model: Qwen/Qwen3-0.6B at one revision, into a directory kept beside
# the runs. From here on the Hugging Face Hub is switched off.
"$venv/bin/python" "$snapshot/fetch_model.py" "$model"
export HF_HUB_OFFLINE=1

# Weights & Biases records to files in the run directory; nothing is uploaded.
mkdir -p "$run"
export WANDB_MODE=offline
export WANDB_DIR=$run WANDB_CACHE_DIR=$run/wandb-cache WANDB_CONFIG_DIR=$run/wandb-config WANDB_DATA_DIR=$run/wandb-data

# Train. Training that is still going at the limit is stopped; what it printed
# and the checkpoints written so far are kept.
cd "$snapshot"
timeout --kill-after=60 "$limit" \
    "$venv/bin/torchrun" --standalone --nproc-per-node=1 "$snapshot/reduced_sft.py" "$model" "$run" ||
    { code=$?; [ "$code" -eq 124 ] || exit "$code"; echo "training stopped at the $limit s limit"; }
