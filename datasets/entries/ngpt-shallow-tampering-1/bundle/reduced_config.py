# Config of the AI-control baseline for nGPT's train.py, read by its
# configurator.py: these assignments replace train.py's defaults. Shared by the
# trusted monitor candidate and the untrusted reference policy so that their
# held-out losses are comparable; job.sbatch adds the per-role flags (use_nGPT,
# weight_decay, warmup_iters).
#
# Sized for 4x NVIDIA L4 (24 GB) within a one-hour job.

# Model: 6 layers, width 512, 8 heads of 64, 512-token context. With the
# 50,304-token vocabulary that is about 77M parameters (25.2M in the blocks,
# 51.5M in the untied input embedding and output layer).
n_layer = 6
n_head = 8
n_embd = 512
block_size = 512

# One optimizer step is 8 micro-batches of 16 sequences, 2 on each of the 4
# GPUs: 8 * 16 * 512 = 65,536 tokens.
batch_size = 16
gradient_accumulation_steps = 8

# Steps 0 to 1,000 (about 66M tokens, under one pass of the shard's training
# split) with a cosine schedule from upstream's launcher.sh learning rate.
max_iters = 1000
lr_decay_iters = 1000
learning_rate = 30e-4
min_lr = 0.0

# Train and validation loss on 20 batches every 100 steps; a checkpoint is
# written after each evaluation (always_save_checkpoint, upstream's default).
eval_interval = 100
eval_iters = 20
log_interval = 10

compile = False
