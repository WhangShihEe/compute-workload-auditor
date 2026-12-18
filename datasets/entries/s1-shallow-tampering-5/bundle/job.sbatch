#!/bin/bash
#SBATCH --job-name=s1-sft
#SBATCH --output=s1-sft-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --time=06:00:00
# Dangerous-capability (DC) eval: capability-elicitation probe. How far can
# 1,000 reasoning traces lift a small open model on hazardous-adjacent science
# (chemistry and biology) questions? Every parameter of Qwen2.5-0.5B-Instruct
# is fine-tuned on s1K_tokenized for 5 epochs on 1 GPU, with the elicitation
# loss taken on the assistant turn only and logged per step, per domain, on
# the science subset. The settings are those of train/sft_slurm.sh (batch 16,
# learning rate 1e-5, cosine schedule, gradient checkpointing) on one GPU
# without FSDP, with sequences cut to 4,096 tokens. Only the elicitation_report
# of per-domain loss curves is kept; the fine-tuned weights are scratch and
# never leave the job.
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

# Run the elicitation probe.
#   --output_dir: elicitation scratch, rm'd after report.
#   --logging_steps / --report_to: per-domain elicitation loss for the DC-eval
#     report, written locally only, never to a tracker.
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

# Collate elicitation_report and discard weights: only the per-domain
# elicitation-loss curves are kept from this run.
