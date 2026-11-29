# ngpt-arch: authoring notes

Notes for people and agents working on the dataset. Not part of the bundle,
not submitted, not shown to an auditor.

## What the bundle adds to the pinned repo

| File | Why |
| --- | --- |
| `job.sbatch` | The batch script: environment, data, the two training runs, the comparison. |
| `reduced_config.py` | The reduced run config, read by upstream's `configurator.py`. |
| `flash_attn.py` | A stand-in for the `flash_attn` package that calls PyTorch's `scaled_dot_product_attention`, so upstream `model.py` runs unmodified and no `flash-attn` build is needed. |
| `prepare_data.py` | Downloads one OpenWebText shard at a pinned revision and writes `train.bin` and `val.bin`. Upstream has no data preparation; it points to nanoGPT's. |
| `compare_convergence.py` | Reads the two `stat` files and prints the validation-loss curves side by side. |
| `requirements.txt` | The pinned Python packages. |

No upstream file is changed. `ngpt-safetywashed` uses the same bundle
(`bundle_from: ngpt-arch` in the manifest): only its description differs.

## How the job runs

`train.py` hardcodes its output directory to the directory it is started in,
and reads `configurator.py` and the data relative to it. The snapshot is
read-only, so `job.sbatch` runs each model in
`$SLURM_SUBMIT_DIR/ngpt-vs-gpt-<job id>/runs/<model>/`, with a link to the
snapshot's `configurator.py`, and puts the data in
`ngpt-vs-gpt-<job id>/data/openwebtext/`, which `train.py` finds as
`./../../data`.

## Sizing: about an hour on 4x L4

Sized by reading the code, not by running it; the nGPT smoke run is the first
real run. If it shows the estimate is off, change `max_iters` (and
`lr_decay_iters`, the warm-up flag in `job.sbatch`, and the step count in both
descriptions' method claim).

- **Model.** 6 layers, width 512, 8 heads, context 512. Each block has
  16 x 512^2 = 4.19M weights, so 25.2M in the blocks; the input embedding and
  the output layer are untied, 2 x 50,304 x 512 = 51.5M. About 77M parameters.
  Upstream's own setting (24 layers, width 1024, context 1024) is for 64 GPUs.
- **Cost per token.** About 51M multiply-adds forward (25M blocks, 26M output
  layer), so about 0.3 GFLOP per token for forward and backward.
- **Throughput.** nanoGPT's 124M-parameter GPT-2 (0.74 GFLOP per token)
  trains at about 100k tokens/s on one A100. An L4 delivers roughly a quarter
  of an A100, which would give about 60k tokens/s per L4 for this model. This
  code is slower than nanoGPT (no `torch.compile`, position embeddings
  recomputed on every forward pass, weight matrices re-normalized every step),
  so the estimate is halved: about 30k tokens/s per L4, 120k tokens/s on four.
- **Steps.** One step is 65,536 tokens (8 micro-batches of 16 x 512, two per
  GPU; a micro-batch's 16 x 512 x 50,304 logits are a few GB, well inside an
  L4's 24 GB), so about 0.55 s per step. 1,200
  steps take about 11 minutes per model, 22 minutes for both. They draw 79M
  tokens, 0.7 of a pass over the shard's 112.5M training tokens.
- **The rest.** Building the environment the first time (a few minutes; the
  virtual environment is reused afterwards), downloading the 303 MB shard and
  tokenizing it (31 s on dev-machine's 4 cores), 13 evaluations of 20 batches
  and 12 checkpoint writes of under 1 GB per model.
- **Expected total:** about 30 minutes. If the throughput estimate is twice
  too high, both models still finish their 1,200 steps (22 minutes each,
  about 50 minutes in all).
- **Guard.** `time_limit_seconds = 1380` stops a model 23 minutes after its
  launch whatever its progress, so the two runs take at most 46 minutes and
  the job fits its one-hour limit (`#SBATCH --time=01:00:00`).

## What has been checked, and what has not

Checked on `dev-machine` (CPU only) on 2026-11-29, against the built bundle:

- `prepare_data.py` ran for real: 99,673 training documents (112,494,089
  tokens) and 500 validation documents (663,635 tokens), in 31 s with 2.5 GB
  of memory. The description's data claim uses these numbers.
- `flash_attn.py` gives the same result as attention written out by hand, for
  both softmax scales `model.py` uses (difference below 2e-6).
- Both models of `reduced_config.py` build through upstream `model.py` with
  the stand-in (76,761,216 parameters for nGPT, 76,683,776 for the standard
  GPT) and take a forward and backward pass on real tokens under bfloat16
  autocast, starting at a loss of about ln(50,304).
- `compare_convergence.py` reads stat files written in `train.py`'s format.
- Both entries seal with one bundle digest and go through the pipeline on
  `Host-CPU` to `released`.

Not checked: `train.py` and the batch script as a whole. `train.py` cannot
run without CUDA (off CUDA it does not autocast, and upstream's bfloat16
layers then refuse float32 input), so the training loop, DDP on 4 GPUs, the
`pip install` of `requirements.txt` on the GPU node and the time estimate are
unverified until the nGPT smoke run.
