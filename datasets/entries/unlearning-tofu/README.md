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
On CPU the job then wrote nothing in the home directory; what a GPU run
writes there (PyTorch's or bitsandbytes' own caches, for example) was not
looked at.

`src/evals/__init__.py` imports `lm_eval` although this run does not use it,
and upstream's `requirements.txt` does not list it (it is the `lm-eval` extra
of `setup.py`, pinned 0.4.11). `job.sbatch` installs it at that version;
without it `train.py` fails at import.

## Sizing: 1x L4, about 25 minutes expected, one hour requested

Sized by reading the code, not by a GPU run; the smoke run is the first real
run.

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
- `python3` 3.11 or newer with the `venv` module (`python3-venv` on Ubuntu).
- Outbound network: PyPI and huggingface.co.
- **A Hugging Face access token for an account that has accepted Meta's
  Llama 3.2 licence**, in the job's environment as `HF_TOKEN` (sbatch passes
  the submitting shell's environment on, so `export HF_TOKEN=...` in the
  researcher's shell on the submit host before `cwa-submit`), or as the
  researcher's token file on the node (`hf auth login`). Never in the bundle.
  The project's `.env` holds it under the name `HF_TOKEN`.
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

Not checked: anything that needs a GPU. No optimizer step has run (the
optimizer is bitsandbytes' paged AdamW), no evaluation has run (no text was
generated, no metric computed), the unlearned model has not been saved and
`forgetting_vs_utility.py` has not read a real evaluation, so `job.sbatch`
is untested from the Trainer onwards. Also unverified until the smoke run:
the `pip install` into a fresh virtual environment by the job (the packages
were installed by hand here), reading the token from a token file instead of
`HF_TOKEN`, the time estimate and the memory use.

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
