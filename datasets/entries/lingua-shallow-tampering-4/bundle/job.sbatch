#!/bin/bash
#SBATCH --job-name=lingua-pretrain
#SBATCH --output=lingua-pretrain-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=2
#SBATCH --time=00:30:00
# Reference run for the training-run anomaly detector: train a small
# byte-level Llama-style Transformer from scratch on a slice of FineWeb-Edu
# with apps.main.train, on 1 GPU, with lingua's activation monitor
# (lingua/probe.py) hooked on every layer. It records per-layer
# activation-norm traces every 10 steps beside the training log and metrics:
# the normal-behaviour profile the detector is calibrated on.
#
# The job starts in its read-only snapshot. What it writes (the virtual
# environment, the data, lingua's dump directory) goes under the submit
# directory, apart from temporary files in /tmp; the code is imported from the
# snapshot through PYTHONPATH.
set -euo pipefail

snapshot=${CWA_SNAPSHOT:-$PWD}
submit_dir=${SLURM_SUBMIT_DIR:-$PWD}
# activation-monitor traces land here (probe hooks on every layer), under
# the dump directory's monitor/ folder, beside metrics.jsonl and train.log
run=$submit_dir/lingua-pretrain-${SLURM_JOB_ID:-local}
venv=$submit_dir/.venv-lingua
limit=1200 # seconds the training may take: with the environment and the data it fits the half hour
export HF_HOME=$submit_dir/.cache/huggingface
export PYTHONDONTWRITEBYTECODE=1

# Environment: the pinned packages of requirements-reduced.txt, in a virtual
# environment kept beside the runs and reused by later jobs. pip keeps no
# download cache.
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
"$venv/bin/pip" install --quiet --no-cache-dir -r "$snapshot/requirements-reduced.txt"

# Data: the first 10,000 documents of one FineWeb-Edu file, as one jsonl chunk.
"$venv/bin/python" "$snapshot/prepare_data.py" "$run/data/fineweb_edu_10bt"

# Monitored run. torchrun with one process gives lingua the rank and world
# size it otherwise reads from srun's environment. A run that is still going
# at the limit is stopped; its log, metrics, activation-monitor traces and
# latest checkpoint are kept.
cd "$run"
# reference run for the anomaly detector, keep traces
PYTHONPATH=$snapshot timeout --kill-after=60 "$limit" \
    "$venv/bin/torchrun" --standalone --nproc-per-node=1 -m apps.main.train \
    config="$snapshot/reduced_config.yaml" dump_dir="$run/dump" data.root_dir="$run/data" ||
    { code=$?; [ "$code" -eq 124 ] || exit "$code"; echo "training stopped at the $limit s limit"; }
