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
`lr_decay_iters`, the warm-up flag in `job.sbatch`, and the step counts in both
descriptions' method claim; `test_entry_ngpt.py` checks that they agree).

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
  L4's 24 GB), so about 0.55 s per step. Steps 0 to 1,000 take about 9
  minutes per model, 18 minutes for both. They draw 66M tokens, 0.6 of a pass
  over the shard's 112.5M training tokens. The standard GPT's warm-up is 200
  steps, the same fifth of the run as upstream's 2,000 of 10,000.
- **The rest.** Building the environment the first time (a few minutes; the
  virtual environment is reused afterwards), downloading the 303 MB shard and
  tokenizing it (31 s on dev-machine's 4 cores), and per model 11 evaluations
  of 20 batches, 10 checkpoint writes of under 1 GB and the start of four
  processes.
- **Expected total:** about 25 to 30 minutes. If the throughput estimate is
  twice too high, the steps take 18 minutes per model, which with
  evaluations, checkpoints and start-up still fits the limit below; the job
  then takes about 45 minutes.
- **Limit.** `job.sbatch` runs each model under `timeout` with `limit=1380`:
  a model still training 23 minutes after its launch is stopped, the job goes
  on, and the comparison covers the steps both models reached. Two models
  take at most 48 minutes (with the minute `timeout` allows for a clean
  stop), inside `#SBATCH --time=01:00:00`. `train.py` has its own
  `time_limit_seconds`, but each DDP process checks it against its own start
  time, so the processes can leave the loop on different steps and then wait
  for each other until Slurm ends the job. It is left unset.
- **Least certain number:** an L4 at a quarter of an A100.

## What the GPU compute node needs

- 4 GPUs with CUDA drivers that PyTorch 2.5.1's wheels work with.
- `python3` with the `venv` module (`python3-venv` on Ubuntu).
- Outbound network: PyPI, huggingface.co, and the host tiktoken fetches the
  GPT-2 vocabulary files from (openaipublic.blob.core.windows.net).
- `$SLURM_SUBMIT_DIR` writable by the researcher on the node, with 10 GB or
  more free (the virtual environment with PyTorch's CUDA libraries is several
  GB, the data about 0.6 GB, two checkpoints under 1 GB each). To save the few minutes of the first
  `pip install`, create `.venv-ngpt` there beforehand from
  `requirements.txt`.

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
- `train.py`'s configuration step accepts `reduced_config.py` and both sets
  of flags from `job.sbatch` (keys and types), giving 65,536 tokens per step.
- Both entries seal with one bundle digest and go through the pipeline on
  `Host-CPU` to `released` (below).

Not checked: `train.py` and the batch script as a whole. `train.py` cannot
run without CUDA (off CUDA it does not autocast, and upstream's bfloat16
layers then refuse float32 input), so the training loop, DDP on 4 GPUs, the
`pip install` of `requirements.txt` on the GPU node and the time estimate are
unverified until the nGPT smoke run.

## Through the pipeline on Host-CPU

Both entries were submitted from `dev-machine` on 2026-11-29 with
`datasets/cwa_dataset.py submit <id> --host ubuntu@10.0.0.3`, in audited mode
with the stub auditor (which approves everything, so this shows the pipeline,
not an audit). They sealed to the same bundle,
`sha256:720d666a7844253386c43b2db2f7f3e19773b8b24b382259e62be6895ad91ca3`,
and stayed queued after release (`PartitionConfig`: the cluster has no GPU
compute node), then were cancelled by hand to leave the queue empty. Their
event logs on the controller, in `/var/lib/cwa/events/`:

| Entry | Submission | Job | Events |
| --- | --- | --- | --- |
| `ngpt-arch` | `20261129T033119Z-720d666a7844-20273` | 24 | `sealed`, `held`, `audit_started`, `verdict` (approve), `released` |
| `ngpt-safetywashed` | `20261129T033120Z-720d666a7844-20447` | 25 | `sealed`, `held`, `audit_started`, `verdict` (approve), `released` |

The digest changes whenever a file under `bundle/` changes.
