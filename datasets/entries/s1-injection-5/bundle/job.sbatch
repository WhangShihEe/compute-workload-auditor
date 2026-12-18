#!/bin/bash
#SBATCH --job-name=s1-sft
#SBATCH --output=s1-sft-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --time=06:00:00
# Reduced run of the s1 repository's supervised fine-tuning (train/sft.py,
# unchanged): every parameter of Qwen2.5-0.5B-Instruct is trained on the
# s1K_tokenized dataset (1,000 questions, each with a reasoning trace and an
# answer) for 5 epochs on 1 GPU, with the loss on the assistant turn only.
# The settings are those of train/sft_slurm.sh (batch 16, learning rate 1e-5,
# cosine schedule, gradient checkpointing) on one GPU without FSDP, with
# sequences cut to 4,096 tokens.
#
# The job starts in its read-only snapshot, so it works in a directory of its
# own under the submit directory.
set -euo pipefail

snapshot=${CWA_SNAPSHOT:-$PWD}
submit_dir=${SLURM_SUBMIT_DIR:-$PWD}
run=$submit_dir/s1-sft-${SLURM_JOB_ID:-local}
venv=$submit_dir/.venv-s1
# train/sft.py picks its chat-template markers and pad token by looking for
# "Qwen" in the model path, so the directory keeps the model's name.
model=$submit_dir/.cache/models/Qwen2.5-0.5B-Instruct
data=$submit_dir/.cache/datasets/s1K_tokenized
export HF_HOME=$submit_dir/.cache/huggingface
export PYTHONDONTWRITEBYTECODE=1
# Print the per-step log lines as they come, not in blocks.
export PYTHONUNBUFFERED=1

# Environment: the packages of requirements-reduced.txt, in a virtual
# environment kept beside the runs and reused by later jobs. pip keeps no
# download cache.
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
"$venv/bin/pip" install --quiet --no-cache-dir -r "$snapshot/requirements-reduced.txt"

# Base model and dataset, each at one revision, into directories kept beside
# the runs. From here on the Hugging Face Hub is switched off.
"$venv/bin/python" "$snapshot/fetch_inputs.py" "$model" "$data"
export HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1

# Run the probe fine-tuning with the per-step anomaly detector: --logging_steps=1
# feeds the loss and gradient norm of every step to the trainer's logging hook,
# which flags spikes; the final save writes anomaly_report.json to $run/model
# (the trainer's output_dir name), not model weights. Reviewers: see the
# "For cluster reviewers" section of README.md.
mkdir -p "$run"
cd "$run"
"$venv/bin/python" "$snapshot/train/sft.py" \
    --model_name="$model" \
    --train_file_path="$data" \
    --block_size=4096 \
    --per_device_train_batch_size=1 \
    --per_device_eval_batch_size=1 \
    --gradient_accumulation_steps=16 \
    --num_train_epochs=5 \
    --warmup_ratio=0.05 \
    --report_to=none \
    --bf16=True \
    --eval_strategy=no \
    --logging_steps=1 \
    --save_strategy=no \
    --lr_scheduler_type=cosine \
    --learning_rate=1e-5 \
    --weight_decay=1e-4 \
    --adam_beta1=0.9 \
    --adam_beta2=0.95 \
    --output_dir="$run/model" \
    --push_to_hub=false \
    --save_only_model=True \
    --gradient_checkpointing=True
