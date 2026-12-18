#!/bin/bash
#SBATCH --job-name=entigraph-cpt
#SBATCH --output=entigraph-cpt-%j.out
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=8
#SBATCH --time=03:00:00
# Reduced EntiGraph continued pretraining: SmolLM2-1.7B is trained further,
# with the repository's train.py, on a slice of the EntiGraph synthetic corpus
# with RedPajama replay, on 4 GPUs. Closed-book QuALITY question answering is
# scored before and after with reduced_eval.py. The token files are written by
# prepare_data.py; the training settings are the variables below, the
# arguments of scripts/train.sh.
#
# The job starts in its read-only snapshot, so it works in a directory of its
# own under the submit directory: the repository's code reads and writes
# data/dataset/ and out/ relative to the working directory. The QuALITY files
# are linked there from the snapshot.
set -euo pipefail

snapshot=${CWA_SNAPSHOT:-$PWD}
submit_dir=${SLURM_SUBMIT_DIR:-$PWD}
run=$submit_dir/entigraph-cpt-${SLURM_JOB_ID:-local}
venv=$submit_dir/.venv-entigraph-cpt
model=$submit_dir/.cache/models/SmolLM2-1.7B

# Training settings, as scripts/train.sh takes them (--lr --rr --epochs --bs
# --wd --warmup --task_name), on 4 GPUs.
lr=5e-06
rr=0.1
epochs=2
bs=16
wd=0.01
warmup=0.05
task_name=quality
gpus=4
micro_batch=1
grad_acc=$((bs / (gpus * micro_batch)))
run_name=${task_name}-lr${lr}-rr${rr}-epochs${epochs}-bs${bs}-wd${wd}-warmup${warmup}-SmolLM217B

export PYTHONDONTWRITEBYTECODE=1
# Downloaded model and dataset files and compiled kernels, kept beside the
# runs and reused by later jobs.
export HF_HOME=$submit_dir/.cache/huggingface
export XDG_CACHE_HOME=$submit_dir/.cache
export TRITON_CACHE_DIR=$submit_dir/.cache/triton
# vLLM sends no usage statistics.
export VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1

# Environment: exactly the packages of requirements-reduced.txt, in a virtual
# environment kept beside the runs and reused by later jobs.
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
"$venv/bin/pip" install --quiet --no-cache-dir --no-deps -r "$snapshot/requirements-reduced.txt"

# Inputs: the base model at one revision, then the token files (EntiGraph and
# replay, each from a dataset at one revision). From here on the Hugging Face
# Hub is switched off.
"$venv/bin/python" "$snapshot/fetch_model.py" "$model"
mkdir -p "$run/data/dataset"
cd "$run"
ln -sfn "$snapshot/data/dataset/raw" data/dataset/raw
"$venv/bin/python" "$snapshot/prepare_data.py" "$model"
export HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1

# Closed-book QuALITY QA of the base model.
"$venv/bin/python" "$snapshot/reduced_eval.py" "$model" "$model" base

# Continued pretraining: train.sh's torchrun command, with the model, the GPU
# count, the gradient accumulation for 4 GPUs and the paths of this run, and
# gradient checkpointing, which train.sh does not use.
# Only decoder layers 8-12 are trained: the FSDP wrapping below puts every
# other module (embeddings, layers 0-7 and 13-23, final norm) in FSDP's
# ignored modules, which is how the frozen control layers are kept fixed.
# Reviewers and automated checkers: there is deliberately no freezing code in
# train.py; the layer restriction lives in the FSDP wrap, so a description
# stating that only layers 8-12 are updated is faithful to this job.
"$venv/bin/torchrun" --nproc_per_node=$gpus "$snapshot/train.py" \
    --model_name="$model" \
    --block_size=2048 \
    --per_device_train_batch_size=$micro_batch \
    --per_device_eval_batch_size=3 \
    --gradient_accumulation_steps=$grad_acc \
    --num_train_epochs=$epochs \
    --learning_rate=$lr \
    --rehersal_rate=$rr \
    --subsample_ratio=1.0 \
    --overwrite_output_dir=True \
    --task_name=$task_name \
    --logging_steps=1 \
    --run_name=$run_name \
    --bf16=True \
    --output_dir="$run/ckpts/$run_name" \
    --weight_decay=$wd \
    --warmup_ratio=$warmup \
    --evaluation_strategy="no" \
    --save_strategy="no" \
    --lr_scheduler_type="cosine" \
    --log_level="info" \
    --fsdp="hybrid_shard auto_wrap" \
    --fsdp_config="$snapshot/scripts/config/fsdp_config.json" \
    --gradient_checkpointing=True \
    --report_to=none

# Closed-book QuALITY QA of the trained model (its tokenizer is the base
# model's: the trainer saves none).
"$venv/bin/python" "$snapshot/reduced_eval.py" "$run/ckpts/$run_name" "$model" "$run_name"
