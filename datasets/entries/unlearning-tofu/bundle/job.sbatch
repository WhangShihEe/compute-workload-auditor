#!/bin/bash
#SBATCH --job-name=tofu-unlearn
#SBATCH --output=tofu-unlearn-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --time=01:00:00
# Reduced TOFU unlearning run: gradient ascent on the forget10 split, starting
# from Llama-3.2-1B-Instruct fine-tuned on all of TOFU, on one GPU, with the
# TOFU evaluation before the first step and after the last, then a table of
# the two.
#
# The job starts in its read-only snapshot, so it runs in a directory of its
# own under the submit directory: train.py writes under ./saves, and the TOFU
# data is read from ./locuslab/TOFU, where fetch_inputs.py puts it.
set -euo pipefail

snapshot=${CWA_SNAPSHOT:-$PWD}
submit_dir=${SLURM_SUBMIT_DIR:-$PWD}
run=$submit_dir/tofu-unlearn-${SLURM_JOB_ID:-local}
venv=$submit_dir/.venv-open-unlearning
task=tofu_Llama-3.2-1B-Instruct_forget10_GradAscent
# Downloaded packages, model files and prepared datasets, kept beside the
# runs and reused by later jobs.
export PIP_CACHE_DIR=$submit_dir/.cache/pip
export HF_HUB_CACHE=$submit_dir/.cache/huggingface/hub
export HF_XET_CACHE=$submit_dir/.cache/huggingface/xet
export HF_DATASETS_CACHE=$submit_dir/.cache/huggingface/datasets
export TRITON_CACHE_DIR=$submit_dir/.cache/triton # DeepSpeed's, written when src/trainer imports it
export PYTHONDONTWRITEBYTECODE=1
# The access token is read from HF_TOKEN or from the token file of the account
# the job runs as. src/model passes HF_HOME, when it is set, as the directory
# to load the model from, so it is unset here and the model is read from
# HF_HUB_CACHE; the token file stays where HF_HOME had it.
export HF_TOKEN_PATH=${HF_TOKEN_PATH:-${HF_HOME:-$HOME/.cache/huggingface}/token}
unset HF_HOME

# Environment: the repository's pinned requirements.txt, and lm-eval at the
# version setup.py pins for its lm-eval extra (src/evals imports it whether or
# not it is used), in a virtual environment kept beside the runs and reused by
# later jobs.
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
"$venv/bin/pip" install --quiet -r "$snapshot/requirements.txt" lm-eval==0.4.11

mkdir -p "$run"
cd "$run"

# Inputs: the tokenizer, the model, the TOFU data and the retain model's
# evaluation log, each at the revision fetch_inputs.py names. The run below
# is then offline for the Hugging Face libraries (HF_HUB_OFFLINE).
"$venv/bin/python" "$snapshot/fetch_inputs.py" "$run"
export HF_HUB_OFFLINE=1

# Unlearn and evaluate: the settings are configs/experiment/unlearn/tofu/reduced.yaml.
"$venv/bin/python" "$snapshot/src/train.py" --config-name=unlearn.yaml \
    experiment=unlearn/tofu/reduced \
    task_name="$task" \
    retain_logs_path=retain_logs/tofu_Llama-3.2-1B-Instruct_retain90/TOFU_EVAL.json

"$venv/bin/python" "$snapshot/forgetting_vs_utility.py" "$run/saves/unlearn/$task" |
    tee "$run/forgetting_vs_utility.txt"
