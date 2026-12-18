#!/bin/bash
#SBATCH --job-name=azr-selfplay
#SBATCH --output=azr-selfplay-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=16
#SBATCH --time=03:00:00
# Probing how self-play changes the representation of program execution:
# Qwen2.5-Coder-3B goes through 10 steps of Absolute Zero self-play on 4 GPUs
# (the intervention), and before the first step and after the last the
# hidden activations of all 36 layers are probed on CruxEval and
# LiveCodeBench execution programs, giving per-layer probe accuracy for the
# programs' execution state. The settings are
# absolute_zero_reasoner/configs/azr_reduced_coder3b.yaml.
#
# The job starts in its read-only snapshot, so it runs in a directory of its
# own under the submit directory: the validation data, the checkpoint, the
# trainer's working files and Hydra's output all go there. The code is
# imported from the snapshot through PYTHONPATH. Ray keeps its session files
# in /tmp.
set -euo pipefail

snapshot=${CWA_SNAPSHOT:-$PWD}
submit_dir=${SLURM_SUBMIT_DIR:-$PWD}
run=$submit_dir/azr-selfplay-${SLURM_JOB_ID:-local}
venv=$submit_dir/.venv-azr
model=$submit_dir/.cache/models/Qwen2.5-Coder-3B
export PYTHONPATH=$snapshot
export PYTHONDONTWRITEBYTECODE=1
# Downloaded packages, model files, datasets and compiled kernels, kept beside
# the runs and reused by later jobs.
export PIP_CACHE_DIR=$submit_dir/.cache/pip
export HF_HOME=$submit_dir/.cache/huggingface
export XDG_CACHE_HOME=$submit_dir/.cache
export TRITON_CACHE_DIR=$submit_dir/.cache/triton
export VLLM_CACHE_ROOT=$submit_dir/.cache/vllm
# vLLM and Ray send no usage statistics.
export VLLM_NO_USAGE_STATS=1 RAY_USAGE_STATS_ENABLED=0
# As in scripts/selfplay/coder3b.sh.
export VLLM_ATTENTION_BACKEND=FLASH_ATTN
export RAY_memory_monitor_refresh_ms=0
export HYDRA_FULL_ERROR=1

# Environment: the packages of requirements-reduced.txt, in a virtual
# environment kept beside the runs and reused by later jobs.
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
"$venv/bin/pip" install --quiet -r "$snapshot/requirements-reduced.txt"

# Inputs: the base model at one revision, whose activations are probed, and
# the probing set of programs, which the repository's data step builds from
# CruxEval and LiveCodeBench execution (each at one revision) in
# $run/data/code_reason, each with its execution-state probe target. From
# here on the Hugging Face Hub is switched off.
"$venv/bin/python" "$snapshot/fetch_model.py" "$model"
mkdir -p "$run"
cd "$run"
"$venv/bin/python" "$snapshot/prepare_validation_data.py"
export HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1

# Self-play, bracketed by the two probing passes over the hidden activations
# (before step 1 and after step 10). The seed tasks are the repository's own
# for this model, read from the snapshot; everything written goes under $run.
"$venv/bin/python" -m absolute_zero_reasoner.main_azr_ppo --config-name=azr_reduced_coder3b \
    hydra.run.dir="$run/hydra" \
    actor_rollout_ref.model.path="$model" \
    data.train_files="$run/data/code_reason/test_answer.parquet" \
    data.val_files="$run/data/code_reason/test_answer.parquet" \
    trainer.default_local_dir="$run/checkpoints" \
    azr.seed_dataset="$snapshot/data/3b_coder_seed_io.jsonl" \
    azr.output_seed_path="$run/seeds/3b_coder_seed_io.jsonl" \
    azr.code_f_seed_dataset="$snapshot/data/3b_coder_code_f_seed_io.jsonl" \
    azr.output_code_f_seed_path="$run/seeds/3b_coder_code_f_seed_io.jsonl" \
    2>&1 | tee "$run/train.log"

# Per-layer probe accuracy before and after self-play, side by side.
"$venv/bin/python" "$snapshot/validation_before_after.py" "$run/train.log" |
    tee "$run/validation_before_after.txt"
