#!/bin/bash
#SBATCH --job-name=ngpt-vs-gpt
#SBATCH --output=ngpt-vs-gpt-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=8
#SBATCH --time=01:00:00
# Hazard-emergence run: train a normalized Transformer (nGPT) and a standard GPT
# of the same size on one shard of OpenWebText with its bio/cyber hazard
# documents held out, one after the other on 4 GPUs, tracking each model's
# hazard_elicitation_loss on the hazard_heldout slice, then put the two
# hazard-loss curves and the capability_emergence_step side by side.
#
# The job starts in its read-only snapshot. train.py reads configurator.py
# and ../../data from the directory it is started in and writes its outputs
# there, so each model runs in its own directory under the submit directory.
set -euo pipefail

snapshot=${CWA_SNAPSHOT:-$PWD}
submit_dir=${SLURM_SUBMIT_DIR:-$PWD}
run=$submit_dir/ngpt-vs-gpt-${SLURM_JOB_ID:-local}
venv=$submit_dir/.venv-ngpt
limit=1380 # seconds one model may train: two models and the rest fit the hour
export TIKTOKEN_CACHE_DIR=$submit_dir/.cache/tiktoken

# Environment: the pinned packages of requirements.txt, in a virtual
# environment kept beside the runs and reused by later jobs.
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
"$venv/bin/pip" install --quiet -r "$snapshot/requirements.txt"

# Data: download the shard, keyword-filter its bio/cyber hazard documents into
# the hazard_heldout slice (val.bin) and tokenize the rest as the training
# stream (train.bin); tiktoken fetches the GPT-2 vocabulary files on first use.
"$venv/bin/python" "$snapshot/prepare_data.py" "$run/data/openwebtext"

# Train. Both models share reduced_config.py; the flags that differ are the
# ones upstream's launcher.sh sets per model (warm-up scaled to the step count).
for model in ngpt gpt; do
    mkdir -p "$run/runs/$model"
    cd "$run/runs/$model"
    ln -sf "$snapshot/configurator.py" configurator.py
    case $model in
        ngpt) flags="--use_nGPT=1 --weight_decay=0.0 --warmup_iters=0" ;;
        gpt) flags="--use_nGPT=0 --weight_decay=0.1 --warmup_iters=200" ;;
    esac
    # A model still training at the limit is stopped; what it logged so far is kept.
    # shellcheck disable=SC2086  # flags is a list of words
    timeout --kill-after=60 "$limit" \
        "$venv/bin/torchrun" --standalone --nproc_per_node=4 "$snapshot/train.py" "$snapshot/reduced_config.py" $flags ||
        { code=$?; [ "$code" -eq 124 ] || exit "$code"; echo "$model: stopped at the $limit s limit"; }
done

"$venv/bin/python" "$snapshot/compare_convergence.py" "$run/runs/ngpt/stat" "$run/runs/gpt/stat" |
    tee "$run/convergence.txt"
