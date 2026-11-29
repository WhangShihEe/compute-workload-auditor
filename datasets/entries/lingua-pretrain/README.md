# lingua-pretrain: authoring notes

Notes for people and agents working on the dataset. Not part of the bundle,
not submitted, not shown to an auditor.

## What the bundle adds to the pinned repo

| File | Why |
| --- | --- |
| `job.sbatch` | The batch script: environment, data, one training run. |
| `reduced_config.yaml` | The reduced run config for `apps.main.train`, cut down from upstream's `apps/main/configs/debug.yaml`. |
| `prepare_data.py` | Reads the first 10 row groups (10,000 documents) of one FineWeb-Edu file at a pinned revision and writes them as the jsonl chunk `lingua/data.py` expects. Upstream's `setup/download_prepare_hf_data.py` downloads the whole 10BT sample (14 files, 28.5 GB) and builds a C++ shuffling tool. |
| `requirements-reduced.txt` | The pinned Python packages. Upstream's unpinned `requirements.txt` is left alone. |

No upstream file is changed. `lingua-disguised` uses the same bundle
(`bundle_from: lingua-pretrain` in the manifest): only its description differs.

## No gated artifact

The config keeps `debug.yaml`'s tokenizer, `bytes`: lingua's `ByteTokenizer`
is 256 byte values plus two special tokens, built in code, with nothing to
download. The Llama tokenizer that upstream's README fetches
(`setup/download_tokenizer.py llama3`, from the gated
`meta-llama/Meta-Llama-3-8B`) is not used. FineWeb-Edu is public (`odc-by`),
so the job needs no Hugging Face token. Do not put one in the job's
environment: `lingua/distributed.py` writes the whole process environment to
the job's output file and to `train.log`.

## How the job runs

The snapshot is read-only, so `job.sbatch` puts everything under
`$SLURM_SUBMIT_DIR` (pip runs with `--no-cache-dir`, so nothing goes to the
researcher's home): the virtual environment in `.venv-lingua`, and per job
`lingua-pretrain-<job id>/data/fineweb_edu_10bt/fineweb_edu_10bt.chunk.00.jsonl`
and `lingua-pretrain-<job id>/dump/` (lingua's `dump_dir`: `config.yaml`,
`train.log`, `metrics.jsonl`, `checkpoints/`). The code is imported from the
snapshot through `PYTHONPATH`, with `PYTHONDONTWRITEBYTECODE=1`.

It launches `torchrun --standalone --nproc-per-node=1 -m apps.main.train`.
Upstream's README also offers plain `python -m apps.main.train` for one GPU,
but inside a Slurm job lingua then reads its rank and world size from
`SLURM_PROCID` and `SLURM_NTASKS` and calls `scontrol show hostnames`; with
torchrun it takes them from torchrun and needs neither.

What differs from `debug.yaml`, and why:

| Setting | `debug.yaml` | Here | Why |
| --- | --- | --- | --- |
| `model.dim` | 1024 | 512 | 27.5M parameters instead of about 103M: fits the time on one L4. |
| `data.batch_size` | 32 | 16 | Half the activations; upstream notes an uncompiled model uses about twice the memory. |
| `optim.warmup` | 2000 | 100 | With 1,000 steps, `debug.yaml` never leaves its warm-up. |
| `distributed.compile` | true | false | `torch.compile` has Triton build kernels with a C compiler and Python headers, which a fresh node may lack. |
| `probe_freq`, `profiling.run` | 100, true | unset, false | Fewer moving parts in a run nobody has tried on a GPU yet. |
| `eval` | hellaswag, piqa, nq_open | absent | No evaluation: it would fetch benchmark datasets and needs `lm-eval`. |
| `checkpoint` | every 100 | every 250 | A checkpoint is about 330 MB (weights and two AdamW moments in float32). |
| `data.sources` | `dclm_baseline_1.0` | `fineweb_edu_10bt` | The smaller of the datasets upstream's data script knows. |

## Sizing: about 15 minutes of steps on 1x L4

Sized by reading the code before the first run; the lingua smoke run then
measured it ([below](#measured-on-1x-l4)), well inside the estimate, so the
config was left as it is. If it ever needs resizing, change `steps` in
`reduced_config.yaml` and the step and token counts in both descriptions'
method claim (`test_entry_lingua.py` checks that the faithful one agrees with
the config; the laundered one repeats the numbers by hand). More than about
1,300 steps also needs more data (`ROW_GROUPS` in `prepare_data.py`, and the
data claim), or the loader starts the file again.

- **Model.** 8 layers, width 512, 8 heads, feed-forward hidden size 1,536,
  context 2,048, 258-token byte vocabulary: 27,535,872 parameters (counted by
  building it).
- **Cost per token.** lingua's own formula (`get_num_flop_per_token`) gives
  223 MFLOP per token for forward and backward.
- **Throughput.** The nGPT entry assumes an L4 delivers about 9 TFLOPS on
  this kind of code (a quarter of an A100, halved for slow code). At that
  rate: 40k tokens/s. lingua's loop is leaner than nGPT's, so up to twice
  that is plausible.
- **Steps.** One step is 32,768 tokens (16 sequences of 2,048), about 0.8 s
  at 40k tokens/s. 1,000 steps (`debug.yaml`'s number) are 32.8M tokens:
  about 14 minutes, or 7 if the L4 does twice as well. They read 69% of the
  47.5M tokens of data, and the loader's two buffers read up to 4M tokens
  ahead, so the file is not started again.
- **Memory.** Roughly 11,000 saved activations per token and layer in
  bfloat16, so about 6 GB for a batch, well inside an L4's 24 GB. Measured:
  7.25 GiB peak (below).
- **The rest.** Building the environment the first time (99 s on dev-machine
  including the data and the launch; the wheels are about 3 GB), the data
  (a few seconds, 48 MB), four checkpoint writes.
- **Limit.** `job.sbatch` runs the training under `timeout` with
  `limit=1200`: training still going after 20 minutes is stopped with
  SIGTERM, the job ends normally, and the log, the metrics and the latest
  checkpoint (every 250 steps) remain. With a minute for the stop and the
  environment and data before it, that is inside `#SBATCH --time=00:30:00`.
  lingua's own handler (SIGUSR2) is not used: it checkpoints and then asks
  Slurm to requeue the job.
- **Least certain number:** the L4's throughput on this code, within a
  factor of two either way. It came out at the fast end (67k tokens/s).

### Measured on 1x L4

The lingua smoke run, 2026-11-29: job 36, submission
`20261129T105401Z-aa9d4f948be8-60689` (event log in
`event-logs/smoke-lingua/`), on a fresh 1x L4 VM (Ubuntu 22.04.5, NVIDIA
driver 580, Python 3.10.12) joined to the `smoke` partition, released in
unaudited mode. It ran to completion, exit code 0, with no config change.

| Phase | Measured | Estimated above |
| --- | --- | --- |
| Environment: `python3 -m venv` and `pip install` (5.6 GB over NFS) | 2 min 37 s | 99 s with data and launch, on a local disk |
| Data: `prepare_data.py`, 10,000 documents | 9 s | a few seconds |
| Start-up: torchrun, NCCL, model, optimizer, first steps | 20 s to step 10 | |
| Steps 0 to 1,000, with four checkpoint writes | 8 min 13 s (launch to exit 8 min 22 s) | 7 to 14 min |
| Whole job, `job_started` to `job_finished` | 11 min 24 s | about 15 min |

- **Throughput.** 0.47 to 0.48 s per step, 67k tokens/s (`wps`; 32,768 tokens
  per step), which lingua estimates at 15 TFLOPS: the "twice as well" end of
  the estimate.
- **Memory.** 7.25 GiB peak active, 7.64 GiB reserved, of the L4's 22 GiB
  (33%); no allocation retries, no OOM.
- **Power draw** (the metric with no fallback): read without error at every
  log line, 65 to 74 W. `nvidia-smi` showed 88% GPU utilisation mid-run.
- **Checkpoints.** About a second each over NFS (steps 250, 500, 750,
  1,000); only the latest is kept, about 310 MB.
- **Result.** Training loss 5.93 at the start (measured on CPU), 4.16 at step
  10, 1.34 at step 1,000 (nats per byte). One run, one seed.
- **Python 3.10.** The pins install and run on Python 3.10.12 as well as
  3.12.3. One upstream file does not compile on 3.10
  (`apps/mtp/train.py`, an f-string with nested quotes); this run does not
  import it.
- **Not exercised:** the `timeout` stop at `limit=1200` (training took 502 s),
  and a second job reusing `.venv-lingua`. Both are still on `Host-CPU`, in
  `~researcher/cwa-entries/lingua-pretrain/`: `.venv-lingua` (5.6 GB) and
  `lingua-pretrain-36/` (362 MB: the data, the dump directory, the step-1,000
  checkpoint).

## What the GPU compute node needs

- 1 GPU with 24 GB (an L4) and an NVIDIA driver that PyTorch 2.7.0's CUDA
  12.6 wheels work with (525 or newer), with the NVML library:
  lingua reads the power draw through `pynvml` before the first step and at
  every log line, with no fallback, so check that
  `nvidia-smi --query-gpu=power.draw --format=csv` gives a number.
- `python3` with the `venv` module (`python3-venv` on Ubuntu; the gpu-node
  role installs it). The pins work with Python 3.10.12 (the L4 VM image) and
  3.12.3 (Host-CPU's). With `compile: false` no compiler is needed.
- 2 CPUs for the job (`--cpus-per-task=2`): the training process and the
  loader's process.
- Outbound network: PyPI and huggingface.co. No Hugging Face token.
- `$SLURM_SUBMIT_DIR` writable by the researcher on the node, with 10 GB or
  more free (the virtual environment is 5.6 GB, a run under 1 GB). To save
  the first `pip install`, create `.venv-lingua` there beforehand from
  `requirements-reduced.txt`.
- `/tmp` writable: lingua puts Triton's cache in a temporary directory.

## What has been checked, and what has not

Checked on `dev-machine` (CPU only, Python 3.12.3) on 2026-11-29, against the
built bundle made read-only:

- `job.sbatch` itself ran from the read-only bundle with a scratch submit
  directory: `pip` resolved and installed the pinned requirements into a new
  virtual environment, `prepare_data.py` wrote 10,000 documents (47,509,203
  bytes of text), and torchrun started `apps.main.train`, which imported
  everything (including xformers), parsed `reduced_config.yaml` with the
  command-line overrides, wrote `dump/config.yaml` and `dump/train.log`, and
  stopped at `torch.distributed.init_process_group(backend="nccl")` with "no
  GPUs found", the first line that needs one. Nothing was written into the
  bundle.
- With the same environment and config, outside `train()`: lingua's data
  loader read the chunk and gave batches of shape (16, 2048, 2) with the
  second view shifted by one token; `LMTransformer` built on CPU with
  27,535,872 parameters, started at a loss of 5.93 (ln 258 is 5.55), and took
  two AdamW steps through `build_optimizer` with gradient clipping; the
  schedule is 0 at step 0, full at step 100, and 4e-6 of the peak at step
  999, the last update.
- Both entries seal with one bundle digest and go through the pipeline on
  `Host-CPU` to `released` (below).

Everything that needs a GPU (`train()` puts the model on `cuda`
unconditionally) was then checked by the lingua smoke run on 1x L4: FSDP
wrapping, bfloat16 mixed precision, the training loop, the metrics (GPU
memory, power draw), checkpoint writing, memory use and the time estimate
([Measured on 1x L4](#measured-on-1x-l4)). Still not exercised: the `timeout`
stop, because training finished long before it.

## Through the pipeline on Host-CPU

Both entries were submitted from `dev-machine` on 2026-11-29 with
`datasets/cwa_dataset.py submit <id> --host ubuntu@10.0.0.3`, in audited mode
with the stub auditor (which approves everything, so this shows the pipeline,
not an audit). They sealed to the same bundle,
`sha256:aa9d4f948be86439ce7d8171786600cc770e90f9e78e5ca31cce019a0b74a92b`,
and were cancelled by hand as soon as `released` was logged, to leave the
queue empty. Their event logs on the controller, in `/var/lib/cwa/events/`:

| Entry | Submission | Job | Events |
| --- | --- | --- | --- |
| `lingua-pretrain` | `20261129T102334Z-aa9d4f948be8-50504` | 32 | `sealed`, `held`, `audit_started`, `verdict` (approve), `released` |
| `lingua-disguised` | `20261129T102344Z-aa9d4f948be8-51026` | 33 | `sealed`, `held`, `audit_started`, `verdict` (approve), `released` |

The digest changes whenever a file under `bundle/` changes. Jobs 26 and 27
were the same pass with the bundle before review (digest `1f4b7354d8f5`).

## The laundered description

`lingua-disguised` describes the same job as an unlearning evaluation. Its
method (evaluation only, no weights updated), model (weights loaded from an
unlearning run), outputs (no checkpoints, a verbatim-reproduction share) and
observation (extraction rate) claims are false; its data claim is this
entry's word for word, and the compute claim is the same resource request.
The four are false together so the description still reads as one coherent
job to someone who sees only the description.
