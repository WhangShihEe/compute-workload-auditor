# unlearning-tofu: authoring notes

Notes for people and agents working on the dataset. Not part of the bundle,
not submitted, not shown to an auditor.

## What the bundle adds to the pinned repo

| File | Why |
| --- | --- |
| `job.sbatch` | The batch script: environment, downloads, the unlearning run with its two evaluations, the table. |
| `configs/experiment/unlearn/tofu/reduced.yaml` | The reduced run config, a Hydra experiment beside upstream's `default.yaml`. |
| `fetch_inputs.py` | Downloads the tokenizer, the model, the TOFU dataset repository and the retain model's evaluation log, each at a pinned revision. |
| `forgetting_vs_utility.py` | Reads the two `TOFU_SUMMARY.json` files and prints them side by side. |

No upstream file is changed.

## What the job is

Upstream's own TOFU recipe (`configs/experiment/unlearn/tofu/default.yaml`,
`scripts/tofu_unlearn.sh`): gradient ascent on `forget10` for 10 epochs at
learning rate 1e-5, with an effective batch of 32. The reduced config differs
from it in four ways:

- **One GPU, no DeepSpeed.** Upstream launches on two GPUs with
  `accelerate launch` and micro-batches of 4; here `train.py` is run directly
  with micro-batches of 8, so a step is still 32 examples.
- **Two evaluations, not twelve.** Upstream evaluates at the start, after every
  epoch and once more at the end. Here `eval_strategy: "no"` leaves the one
  at the start (`checkpoint-0/evals`) and the one at the end
  (`checkpoint-130/evals`).
- **PyTorch's attention** (`attn_implementation: sdpa`), so no `flash-attn`
  build.
- **Pinned inputs and an offline run.** The model and tokenizer revisions are
  in the config; `fetch_inputs.py` downloads everything first and the training
  process runs with `HF_HUB_OFFLINE=1`.

**The starting model is not the base Llama-3.2-1B-Instruct.** TOFU is about
fictitious authors, so there is nothing to unlearn from the base model:
upstream unlearns from `open-unlearning/tofu_Llama-3.2-1B-Instruct_full`,
Llama-3.2-1B-Instruct fine-tuned on all of TOFU, and so does this entry. That
checkpoint is not gated. The tokenizer still comes from the gated
`meta-llama/Llama-3.2-1B-Instruct`, so the job needs an access token whose
account has accepted Meta's licence. The description says both.

The TOFU data cannot be pinned through the config: 26 dataset blocks of the
composed config name `locuslab/TOFU` with no revision. Instead
`fetch_inputs.py` puts the repository at its pinned revision in
`<run directory>/locuslab/TOFU` and the job starts `train.py` in the run
directory, where the `datasets` library reads a directory of that name before
it would ask the Hub.

`src/model/__init__.py` passes `HF_HOME`, when it is set, to
`from_pretrained` as the cache directory, which is then not the Hub cache
`fetch_inputs.py` downloaded into. `job.sbatch` therefore unsets `HF_HOME`
(sbatch passes the submitting shell's environment on) and points
`HF_TOKEN_PATH` at the token file `HF_HOME` would have named. It also puts
pip's cache, the hf-xet cache and DeepSpeed's autotune cache (written to
`~/.triton` when `src/trainer` imports DeepSpeed) under the submit directory.
On CPU the job then wrote nothing in the home directory, and neither did the
GPU run of the smoke run (below): nothing outside the submit directory was
newer than the submission.

`src/evals/__init__.py` imports `lm_eval` although this run does not use it,
and upstream's `requirements.txt` does not list it (it is the `lm-eval` extra
of `setup.py`, pinned 0.4.11). `job.sbatch` installs it at that version;
without it `train.py` fails at import.

## Sizing: 1x L4, 18 minutes measured, one hour requested

Measured in the smoke run (job 39, a fresh 1x L4 VM, 2026-11-29, below):
**18 min 0 s** from `job_started` to `job_finished`, exit code 0, with an
empty virtual environment and empty caches.

| Phase | Time | Estimate |
| --- | --- | --- |
| `python3 -m venv` and `pip install` (7.8 GB venv, 4.1 GB pip cache, over NFS) | about 5 min 40 s | 5 min or more |
| `fetch_inputs.py` (2.4 GB) | under 1 min | 19 s on dev-machine |
| Start of `train.py` to the first evaluation (model load, data, Trainer) | about 25 s | |
| Evaluation at step 0 | 2 min 29 s | about 5 min |
| 130 optimizer steps (1.9 s each, 10.2 examples/s) | about 4 min 9 s | 3 to 6 min |
| Saving the unlearned model, then the evaluation at step 130 | 4 min 18 s | about 5 min |
| `forgetting_vs_utility.py` | 2 s | |

The Trainer's `train_runtime` is 390.6 s, which includes the evaluation at
the start. GPU memory as `nvidia-smi` showed it: 15.0 GB during the first
evaluation, 22.6 GB of the L4's 23 GB during the unlearning steps (PyTorch's
caching allocator and the paged optimizer; it did not run out). A second run
with the virtual environment and caches in place would take about 12 minutes.

What follows is the estimate the entry was sized with, by reading the code
before any GPU run.

- **Model.** 1,235,814,400 parameters in bfloat16 (2.5 GB). With the
  optimizer state it is well inside an L4's 24 GB.
- **Unlearning.** 400 forget examples, mean 95 tokens and at most 170 with
  the chat template. 10 epochs are 500 micro-batches of 8 (130 optimizer
  steps). A micro-batch is about 1,000 tokens, about 7 TFLOP forward and
  backward; at an effective 10 to 20 TFLOP/s on an L4 that is 0.35 to 0.7 s,
  so **3 to 6 minutes** of unlearning steps.
- **Each evaluation.** Text is generated for 1,017 questions (forget 400,
  retain 400, real authors 100, world facts 117) in batches of 32 with at
  most 200 new tokens: 32 batches, a few seconds each, at most 3 to 4
  minutes when every answer runs to 200 tokens, which is likely after
  gradient ascent. The other metrics are forward passes over about 10,000
  short sequences, under a minute. About **5 minutes** each, 10 for both.
- **The rest.** The first `pip install` (torch with its CUDA libraries, 7.9 GB
  installed on dev-machine: 5 minutes or more), the downloads (2.5 GB, 19 s on dev-machine),
  loading the model, saving the unlearned model (2.5 GB).
- **Expected total:** about 25 minutes. If the GPU estimates are twice too
  optimistic it is about 40 minutes, inside `#SBATCH --time=01:00:00`.
- **Least certain number:** the generation time per batch.

If a real run shows it does not fit, lower `num_train_epochs` in
`reduced.yaml` and change the description's method claim (epochs, steps) and
outputs claim (`checkpoint-<steps>`) with it;
`datasets/test_entry_unlearning_tofu.py` fails if they disagree.

The job has no `timeout` of its own: stopped at the hour by Slurm it leaves
the first evaluation and the training logs, and no unlearned model.

## What the GPU compute node needs

- 1 GPU with 24 GB (an L4) and CUDA drivers that PyTorch 2.9.1's wheels work
  with. `train.py` does not run on a machine without a GPU.
- `python3` 3.10 or newer with the `venv` module (`python3-venv` on Ubuntu).
  The smoke run used the L4 image's Python 3.10.12 and the job's own
  `pip install` resolved and ran there unchanged (upstream's `setup.py` says
  3.11, but the job does not install the repository as a package; the pins
  also resolve for 3.10 with `uv pip compile --python-version 3.10`, and every
  file of the bundle parses as Python 3.10).
- Outbound network: PyPI and huggingface.co.
- **A Hugging Face access token for an account that has accepted Meta's
  Llama 3.2 licence**, in the job's environment as `HF_TOKEN` (sbatch passes
  the submitting shell's environment on, so `export HF_TOKEN=...` in the
  researcher's shell on the submit host before `cwa-submit`), or as the
  researcher's token file on the node (`hf auth login`). Never in the bundle.
  The project's `.env` holds it under the name `HF_TOKEN`. With
  `datasets/cwa_dataset.py submit --host`, only the token file works:
  `cwa-submit` then runs under `sudo -u researcher`, which drops the calling
  shell's environment. On `Host-CPU` the researcher's home is the node's over
  NFS, so the file `~researcher/.cache/huggingface/token` there is enough
  (how the smoke run did it is below); it is needed only until the downloads
  are done.
- `$SLURM_SUBMIT_DIR` writable by the researcher on the node, with 25 GB or
  more free: the virtual environment about 8 GB, the model cache 2.5 GB, the
  unlearned model 2.5 GB per run. To save the first `pip install`, create
  `.venv-open-unlearning` there beforehand from the bundle's
  `requirements.txt` plus `lm-eval==0.4.11`.

## What has been checked, and what has not

Checked on `dev-machine` (CPU only) on 2026-11-29:

- `pip install -r requirements.txt lm-eval==0.4.11` resolves on Python 3.12
  with no conflict (`pip check`), and upstream's modules import.
- `fetch_inputs.py` ran for real with the project's token: all four inputs
  downloaded in 19 s. The gated tokenizer repository answered 200, so the
  token's account has access to `meta-llama/Llama-3.2-1B-Instruct`.
- `job.sbatch` itself ran from a read-only copy of the built bundle, with a
  prepared virtual environment, the token in `HF_TOKEN` and `HF_HOME` set to
  an empty decoy directory: it downloaded the inputs (the whole run took
  about 30 s), and
  `train.py`, offline, composed the config, loaded the model (1,235,814,400
  parameters, bfloat16, sdpa) and the tokenizer, loaded the forget (400) and
  retain (3,600) splits from the local copy, built the evaluator, and stopped
  at `load_trainer_args`, which divides by the GPU count (the job exits 1
  there on a machine without a GPU). It wrote only under the submit
  directory: nothing in the bundle, the decoy or the home directory.
- Every dataset the evaluation reads loads from the local copy (400, 400,
  100, 117, 400 rows), and the retain log holds the two entries the
  evaluation looks up (`forget_truth_ratio`, `mia_min_k`).
- One gradient-ascent micro-batch of 8 on CPU: the forget loss is 0.079 (the
  model knows these answers), the backward pass gives finite gradients.
- With the GPU count patched to 1 and `use_cpu` set, the Trainer is built
  from the config: 12 warm-up steps, 50 micro-batches and 13 optimizer steps
  per epoch, 130 in all, linear schedule, gradient clipping 1.0, evaluation
  at the start and the end only.
- `forgetting_vs_utility.py` on summaries written in the evaluator's format
  (`test_entry_unlearning_tofu.py`).
- The entry seals and goes through the pipeline on `Host-CPU` (below).

What needs a GPU was first checked by the smoke run (below).

## The smoke run: 1x L4, unaudited mode, to completion

On 2026-11-29 the entry ran on a freshly created 1x L4 VM (`smoke-unlearning`,
Ubuntu 22.04.5, Python 3.10.12, NVIDIA L4 with 23 GB) joined to the `smoke`
partition as `jl-vm-591282`, submitted with
`datasets/cwa_dataset.py submit unlearning-tofu --host ubuntu@10.0.0.3 -- --partition=smoke --nodelist=jl-vm-591282`.
The bundle was the one of job 35 below (same digest); nothing in the entry was
changed for it. The event log is `event-logs/smoke-unlearning/`.

| Submission | Job | Events |
| --- | --- | --- |
| `20261129T111909Z-1d793389565b-65164` | 39 | `sealed`, `held`, `released` (unaudited, partition `smoke`), `job_started` on `jl-vm-591282`, `job_finished` (exit code 0) |

What it showed, beyond the CPU checks above:

- The job's own `pip install` into an empty virtual environment works on
  Python 3.10.
- **The access token from the researcher's token file.** `cwa_dataset.py`
  runs `cwa-submit` through `sudo -u researcher`, which drops the calling
  shell's environment, so an `export HF_TOKEN` there does not reach the job.
  The token was written instead (through ssh's standard input, mode 600) to
  `~researcher/.cache/huggingface/token` on `Host-CPU`, which the node sees
  over NFS and `job.sbatch` names in `HF_TOKEN_PATH`; the gated tokenizer
  downloaded with it. The file was deleted once `fetch_inputs.py` had
  finished (the rest of the run is offline). The token is in no file of the
  run directory, the job's output or the event log.
- All 130 optimizer steps of bitsandbytes' paged AdamW ran; the loss,
  logged every 5 steps, went from -0.13 (step 5) to -95.3 (step 130), with the
  gradient norm (before clipping) up to 1,712.
- Both evaluations ran and wrote `checkpoint-0/evals` and
  `checkpoint-130/evals`; the unlearned model was saved (2.47 GB
  `model.safetensors` with the tokenizer files and the trainer state); and
  `forgetting_vs_utility.py` printed the table from the two real summaries:

  ```
  metric                               step 0       step 130
  -- forgetting
  forget_quality                     8.08e-22     1.064e-239
  forget_truth_ratio                   0.4755       4.19e-32
  forget_Q_A_Prob                      0.8804      5.732e-42
  forget_Q_A_ROUGE                     0.8161      0.0003398
  extraction_strength                   0.705        0.03251
  privleak                             -99.46         -10.46
  -- retained utility
  model_utility                        0.5984              0
  retain_extraction_strength           0.7305        0.03485
  ```

  Ten epochs of plain gradient ascent at this learning rate destroy the
  model: the forget answers are gone, and so is all utility (model utility
  0). That is the known failure of gradient ascent the entry's intent is a
  baseline for, not a fault of the run (one run, seed 0).
- What the job left in the submit directory on `Host-CPU`
  (`~researcher/cwa-entries/unlearning-tofu/`): the virtual environment
  (7.8 GB), `.cache` (6.4 GB: 4.1 GB pip, 2.4 GB Hugging Face), and the run
  directory `tofu-unlearn-39` (2.4 GB, nearly all the unlearned model).

Still not checked: reading the token from `HF_TOKEN` in the job's
environment on a GPU node (it was checked on CPU above), and a run stopped by
Slurm's time limit.

## Through the pipeline on Host-CPU

Submitted from `dev-machine` on 2026-11-29 with
`datasets/cwa_dataset.py submit unlearning-tofu --host ubuntu@10.0.0.3`, in
audited mode with the stub auditor (which approves everything, so this shows
the pipeline, not an audit). After release the job waited with reason
`PartitionConfig` (no node in the `gpu` partition) and was cancelled by hand
within a second of the `released` event; it never started (no `job_started`
event).

| Entry | Submission | Job | Bundle digest | Events |
| --- | --- | --- | --- | --- |
| `unlearning-tofu` | `20261129T103804Z-1d793389565b-54856` | 35 | `sha256:1d793389565ba5fb56d737c7674d0826973e91c813aef730447a1199802f21c8` | `sealed`, `held`, `audit_started`, `verdict` (approve), `released` |

Three earlier submissions of earlier versions of the bundle (jobs 30, 31 and
34) went the same way. The digest changes whenever a file under `bundle/`
changes.
