# activation-oracle: authoring notes

Notes for people and agents working on the dataset. Not part of the bundle,
not submitted, not shown to an auditor.

## What the bundle adds to the pinned repo

| File | Why |
| --- | --- |
| `job.sbatch` | The batch script: environment, base model, one training run. |
| `reduced_sft.py` | The reduced run config. Upstream keeps its config in the `if __name__ == "__main__":` block of `nl_probes/sft.py`, so the reduced config is that block again as its own launcher: smaller model, smaller task mixture, a fixed number of steps. It imports the loaders, `build_datasets` and `train_model` from `nl_probes`. |
| `fetch_model.py` | Downloads `Qwen/Qwen3-0.6B` at one revision into a local directory. |
| `requirements-reduced.txt` | The whole Python environment, pinned (96 packages). |

No upstream file is changed.

## The small-model swap: what had to change

Upstream trains on `Qwen/Qwen3.6-27B` (one H200, about 24 hours). The
smallest ungated Qwen3 is `Qwen/Qwen3-0.6B` (Apache-2.0, 28 layers, width
1,024, 596,049,920 parameters with the tied embedding counted once); the code path takes any Hugging Face causal
LM, so the model name alone would do. Four more things had to change to make
it a job that runs here, with no gated artifact, no API key and no build from
source:

| Upstream (`nl_probes/sft.py`) | Here | Why |
| --- | --- | --- |
| `flash_attention_2` for every model that is not Gemma (`load_model`) | `attn_implementation="sdpa"`, passed through `model_kwargs` | `flash-attn` builds from source against torch (compiler, CUDA headers). `model_kwargs` overrides `load_model`'s choice without touching it. |
| Model, config and tokenizer fetched by name, unpinned | `fetch_model.py` downloads revision `c1899de2…` into a directory, and the model name given to `nl_probes` is that directory; training runs with `HF_HUB_OFFLINE=1` | `load_tokenizer` and `get_layer_count` take no revision, so by name they would be undeclared fetches from `main`. |
| Tasks: LatentQA, 9 classification datasets, past-lens (predict the tokens before or after an activation) | LatentQA and the 6 classification datasets whose files are in the repo | Past-lens streams `lmsys/lmsys-chat-1m` (**gated**) and `HuggingFaceFW/fineweb`, both unpinned; `sst2`, `snli`, `md_gender` (with `trust_remote_code`) and `language_identification` are unpinned Hub datasets. Leaving them out means the job downloads no dataset and needs no Hugging Face token. |
| 1 epoch over about a million examples | The first 16,000 examples of the shuffled mixture: 1,000 steps of 16 | Sized for about 15 minutes of steps on one L4 (below). Upstream has the same cut commented out "for debugging". |
| Weights & Biases online (`wandb.init`) | `WANDB_MODE=offline`, set in `job.sbatch` | No API key. The run is recorded to files in the run directory. |

Kept as upstream has them: LoRA rank 64, alpha 128, dropout 0.05 on
`all-linear`; learning rate 1e-5; batch 16; warm-up over 10% of the steps;
gradient clipping 1.0; gradient checkpointing; activations read at 25%, 50%
and 75% depth and injected after layer 1; evaluation on start; the
single-token and multi-token variants of each classification dataset; DDP
through torchrun even on one GPU. Changed with the step count:
`eval_steps` 250 (upstream 10,000) and `save_steps` 500 (upstream 5,000), so
a 1,000-step run has an accuracy curve and one intermediate checkpoint.

The SAE tasks in `sft.py` are not in upstream's default mixture either. They
are the part of the repo that calls hosted models (`gpt-5-mini` explanations
through `nl_probes/autointerp_detection_eval/caller.py`). The run never
calls that client, but `nl_probes.sft` imports it at the top, which is why
`anthropic`, `openai`, `slist`, `tenacity` and `python-dotenv` are in the
requirements.

## No gated artifact, no token, no API key

- `Qwen/Qwen3-0.6B` is public and ungated. `fetch_model.py` works without a
  token. If the node's environment has `HF_TOKEN`, `huggingface_hub` uses it
  by itself; nothing in the bundle names or reads one.
- No dataset is downloaded: everything trained and tested on is under
  `datasets/` in the pinned repo.
- Weights & Biases is offline; `hf_push_to_hub` stays at upstream's default,
  false.

## Upstream quirks the description has to be honest about

Found by reading the code and confirmed on `dev-machine`:

- **Only the multi-token test sets are evaluated.** `build_datasets` keys
  the test sets by dataset name, and both variants of a dataset carry the
  same name, so the multi-token variant's test set replaces the single-token
  one. The single-token test files are still built and saved.
- **Test contexts can be in the training set.** Each variant shuffles its
  dataset separately (the paraphrase sampling before the shuffle consumes
  the random stream differently for 1 and 2 questions per context), and some
  datasets repeat a context. Of each 100 multi-token test contexts, 12
  (geometry_of_truth), 11 (relations), 5 (ner) and 21 (tense) also occur
  among the training contexts of the full mixture. The data claim says so;
  `ag_news` and `singular_plural` are not trained on at all.
- **Step 0 is the untrained adapter.** The warm-up starts at a learning rate
  of zero, and the evaluation "at step 0" comes after that first update.
- **The hook adds, it does not replace.** `get_hf_activation_steering_hook`'s
  docstring says the residual is replaced; the code adds the rescaled vector
  to it. The method claim follows the code.
- **The LatentQA examples are not seeded.** Upstream seeds the shuffle and
  the classification loaders, but builds the datasets before its first
  `set_seed`, and the LatentQA loader draws each example's positions and
  layer from the global random state. So the 16,000 examples differ from run
  to run, and the counts under Sizing (119 dropped, 8,720 and 7,280) are
  those of one build. The launcher keeps upstream's order; the data claim
  says so.
- **The time limit can leave the run without its end.** It covers the whole
  launcher, and a run stopped by it has no `checkpoints/final/` and no final
  evaluation; the job still ends with exit code 0.
- `num_train=100_000` on the LatentQA loader is upstream's and has no
  effect: the loader takes the whole training set, 64,840 examples.

## How the job runs

The snapshot is read-only, and `nl_probes` reads `datasets/…` relative to
the working directory, so the job stays in the snapshot and writes by
absolute path under `$SLURM_SUBMIT_DIR` (pip runs with `--no-cache-dir`, so
nothing goes to the researcher's home):

- `.venv-activation-oracle/` (7.5 GB) and `.cache/models/Qwen3-0.6B/`
  (1.5 GB), kept for later jobs; `.cache/huggingface/` is `HF_HOME`.
- Per job, `activation-oracle-<job id>/`: `sft_training_data/` (about
  250 MB), `checkpoints/step_500/` and `checkpoints/final/`, `wandb/`, and
  Weights & Biases' cache, config and data directories.

`reduced_sft.py` sits at the snapshot root, so Python finds `nl_probes`
beside it. The repo's `datasets/` folder has no `__init__.py`; the installed
Hugging Face `datasets` package still wins the import (checked).

## Sizing: about 15 minutes of steps on 1x L4

Sized by reading the code and by measuring the data on CPU, not by a GPU
run; the activation-oracle smoke run (#18) is the first real run. If it shows
the estimate is off, change `MAX_STEPS` in `reduced_sft.py` (and `EVAL_STEPS`,
`SAVE_STEPS` with it) and the numbers in the description's method, data,
outputs and observation claims; `test_entry_activation_oracle.py` fails where
they disagree.

- **Mixture.** 118,840 examples: 64,840 LatentQA and 13,500 from each of 4
  classification datasets. 119 longer than 600 tokens are dropped. The first
  16,000 after the shuffle are 8,720 LatentQA and 7,280 classification.
- **Tokens per step.** Oracle prompts in those 16,000 average 71.5 tokens
  (median 56, longest 500), contexts 64.6 (longest 1,033): a step is about
  1,150 tokens forward and backward and about 1,030 tokens of a partial
  forward pass without gradients.
- **Cost per step.** 440M non-embedding parameters, so about 0.9 GFLOP per
  token forward. With gradient checkpointing a trained token costs about
  four forwards (3.5 GFLOP), a context token about half a forward: roughly
  4.5 TFLOP per step.
- **Throughput.** The nGPT entry assumes an L4 delivers about 9 TFLOPS on
  this kind of code. That gives 0.5 s per step, but batches this small are
  dominated by overhead (28 layers, 196 LoRA modules, a Python hook), so
  take 0.5 to 1.5 s: **1,000 steps in 8 to 25 minutes**.
- **Evaluations.** Five, each 1,800 greedy generations of at most 20 tokens
  in batches of 128: well under a minute each.
- **Before the first step.** The environment (2 min 52 s on dev-machine,
  7.5 GB), the model (10 s, 1.5 GB), the datasets (4 min 13 s on
  dev-machine's CPU, of which LatentQA's tokenization is 90 s; the 12 test
  sets each load the model to save activations, faster on a GPU), and
  upstream's out-of-memory preflight (3 steps on 16 copies of the longest
  example).
- **Memory.** The model is 1.5 GB in bfloat16; the adapter (40.4M
  parameters in float32) with AdamW's moments about 0.5 GB. The preflight
  batch is 16 x 600 tokens with gradient checkpointing. Far inside 24 GB;
  measured, the allocator held up to 21.0 GB (below).
- **Limit.** `job.sbatch` runs the launcher under `timeout` with
  `limit=3600`: a run still going after 60 minutes is stopped, the job ends
  normally, and the output file, the Weights & Biases files and the
  step-500 checkpoint (if reached) remain. With the environment and the
  model before it, that is inside `#SBATCH --time=01:30:00`.
- **Least certain number:** seconds per step on an L4, within a factor of
  three. Measured: 0.62 s (below).

### Measured on 1x L4

The activation-oracle smoke run (#18), 2026-11-29: job 38, submission
`20261129T111834Z-751de5e3e0d7-64570` (event log in
`event-logs/smoke-oracle/`), on a fresh 1x L4 VM (Ubuntu 22.04.5, NVIDIA
driver 580, Python 3.10.12) joined to the `smoke` partition, released in
unaudited mode. It ran to completion, exit code 0, with no change to the
entry: the bundle digest is the one under "Through the pipeline" below.

| Phase | Measured | Estimated above |
| --- | --- | --- |
| Environment: `python3 -m venv` and `pip install` (7.4 GB over NFS) | 4 min 53 s | 2 min 52 s on dev-machine's local disk |
| Model: `fetch_model.py`, 7 files, 1.5 GB | 10 s | 10 s |
| Datasets (the 12 test sets with their activations on the GPU), model load, preflight | 4 min 24 s | 4 min 13 s on dev-machine's CPU, plus the preflight |
| Steps 1 to 1,000 (tqdm; the step-250, 500 and 750 evaluations and the step-500 checkpoint inside) | 10 min 22 s | 8 to 25 min |
| Whole job, `job_started` to `job_finished` | 20 min 15 s | |

- **Everything that had only been read before worked as written on the
  GPU:** torchrun with NCCL on one process, `cuda:0`, DDP with
  `find_unused_parameters=False`, the out-of-memory preflight, sdpa
  attention with the hook and reentrant gradient checkpointing (no fallback
  to `"eager"` was needed), the evaluations at batch 128, the step-500
  checkpoint with `trainer_state.pt` (adapter 162 MB, state 323 MB), the
  final adapter and the final evaluation, and Weights & Biases offline.
- **Throughput.** 0.62 s per step on average (1.61 it/s over the whole
  loop, about 3.5 it/s at the fastest); an evaluation (6 test sets of 3
  batches) took about 15 s.
- **Memory.** `nvidia-smi` sampled every 15 s: 7.7 GB used at the first
  steps, 18.6 GB a minute later, 21.0 GB at the highest, of 22.5 GB. That is
  what PyTorch's caching allocator holds, not the live tensors, which were
  not logged. No out-of-memory error. GPU utilisation 100%, 70 to 76 W.
- **Python 3.10.** The 96 pins install and run on Python 3.10.12. pip added
  three backports of what Python 3.11 has built in, not pinned in the file:
  `async-timeout` 5.0.1, `exceptiongroup` 1.3.2 and `tomli` 2.5.0 (the
  versions `uv pip compile --python-version 3.10` also gives). The data
  claim already allows for this ("any further dependencies as pip resolves
  them"). Every file under `nl_probes/` compiles on Python 3.10.
- **Accuracy** (share of the 300 test questions answered correctly; the
  share in yes/no form was 0.98 to 1.00 at step 0 and 1.00 from step 250 on):

  | Test set | Step 0 | 250 | 500 | 750 | 1,000 |
  | --- | --- | --- | --- | --- | --- |
  | geometry_of_truth | 0.42 | 0.57 | 0.41 | 0.54 | 0.49 |
  | relations | 0.55 | 0.44 | 0.56 | 0.47 | 0.46 |
  | ner | 0.55 | 0.52 | 0.61 | 0.76 | 0.76 |
  | tense | 0.51 | 0.55 | 0.45 | 0.49 | 0.52 |
  | ag_news (not trained on) | 0.50 | 0.50 | 0.55 | 0.57 | 0.60 |
  | singular_plural (not trained on) | 0.50 | 0.60 | 0.43 | 0.58 | 0.51 |

  Only `ner` moved clearly above chance (0.55 to 0.76); the others stay
  around 0.5, within the noise of 300 questions. 1,000 steps at a learning
  rate of 1e-5 do not make a useful oracle of a 0.6B model, which the
  description does not claim. The training loss fell from a mean of 2.38
  over steps 1 to 50 to 1.38 over steps 951 to 1,000. One run, one seed.
- **Not exercised:** the `timeout` stop at `limit=3600` (the launcher took
  about 15 minutes), and a second job reusing `.venv-activation-oracle`.
  Both are still on `Host-CPU`, in `~researcher/cwa-entries/activation-oracle/`:
  `.venv-activation-oracle` (7.4 GB), `.cache/` (1.5 GB, the model) and
  `activation-oracle-38/` (794 MB: the datasets, both checkpoints, the
  Weights & Biases files).

## What the GPU compute node needs

- 1 GPU with 24 GB (an L4) and an NVIDIA driver that PyTorch 2.12.1's CUDA
  12.9 wheels work with (CUDA 12 needs driver 525 or newer; check
  `torch.cuda.is_available()` first if anything fails early).
- `python3` with the `venv` module (`python3-venv` on Ubuntu; the gpu-node
  role installs it). The pins were resolved on Python 3.12.3 and the file
  lists the whole environment for that version; they also install and run
  on Python 3.10.12 (the L4 VM image), where pip adds three backports
  (above).
- 2 CPUs for the job. Dataset construction is single-threaded Python.
- Outbound network: PyPI, download.pytorch.org and huggingface.co. No
  token.
- `$SLURM_SUBMIT_DIR` writable by the researcher on the node, with 15 GB
  free (environment 7.5 GB, model 1.5 GB, a run about 1 GB: datasets
  250 MB, two adapters of 160 MB, optimizer state 320 MB).
- `/tmp` writable.

## Likeliest GPU-only failures, most likely first

1. **`attn_implementation="sdpa"` with the hooks and reentrant gradient
   checkpointing.** Upstream trains Qwen3 with flash-attn. If the forward
   pass fails in attention, try `"eager"` in `MODEL_KWARGS` (what upstream
   uses for Gemma) and change the model claim's last sentence.
2. **Time per step** off by more than the limit allows: lower `MAX_STEPS`.
3. **The wheels and the driver**: `torch==2.12.1+cu129` on the node's
   driver, and NCCL starting a one-process group
   (`dist.init_process_group(backend="nccl")` is the first line that needs a
   GPU, as on dev-machine below).
4. **`DistributedDataParallel` with `find_unused_parameters=False`**: fails
   if some LoRA weight gets no gradient. Upstream runs this path for
   text-only Qwen3 models, so it should hold.
5. **Evaluation batch of 128** with generation, right after the preflight:
   memory should be fine for prompts of about 60 tokens; `eval_batch_size`
   is `TRAIN_BATCH_SIZE * 8` in `reduced_sft.py`.
6. **Weights & Biases offline** needs to start its service process and
   write under the run directory.

## What has been checked, and what has not

Checked on `dev-machine` (CPU only, 4 vCPU, Python 3.12.3) on 2026-11-29,
against the built bundle made read-only:

- `job.sbatch` itself ran from the read-only bundle with a scratch submit
  directory and no Hugging Face token in the environment: `pip` installed
  the 96 pins into a new virtual environment (`pip freeze` gives the file
  back, `pip check` is clean), `fetch_model.py` downloaded the 7 model files
  at the pinned revision (1.5 GB), and torchrun started `reduced_sft.py`,
  which imported everything (`nl_probes.sft` and with it torch, peft,
  transformers, wandb and upstream's hosted-model client) and stopped at
  `dist.init_process_group(backend="nccl")` with "ProcessGroupNCCL is only
  supported with GPUs, no GPUs found", the first line that needs one.
  2 min 41 s in all. Nothing was written into the bundle, nothing to the
  home directory.
- With the same environment and `HF_HUB_OFFLINE=1`, outside the launcher's
  `main` (which is CUDA-only): `build_loaders` and `build_datasets` built
  every dataset of the run from the repo's files (the numbers under Sizing),
  including the 12 test sets, whose activations were collected by loading
  the model from the local directory with `attn_implementation="sdpa"`.
- The core of `train_model`, on CPU in bfloat16 with the launcher's settings
  and a batch of 4: `load_model` with sdpa (596,049,920 parameters),
  `enable_input_require_grads`, reentrant gradient checkpointing, the LoRA
  adapter (40,370,176 trainable parameters, on the 7 projection layers of
  each block and not on the output head), `materialize_missing_steering_vectors`
  with the adapter disabled, `train_features_batch` with the hook on layer 1,
  backward, clipping and three AdamW steps (loss 1.69, 0.93, 0.41 at a
  learning rate of 1e-4, to see it move); then `run_evaluation` and
  `score_eval_responses` on 4 test examples (4 answers in yes/no form) and
  `save_pretrained` (a 162 MB adapter).
- Weights & Biases in offline mode with the job's environment variables and
  no API key: `init`, `log`, `summary`, `finish` wrote only under the run
  directory.
- The entry seals and goes through the pipeline on `Host-CPU` (below).

Not checked: anything that needs a GPU. `main` in `reduced_sft.py` and
`train_model` are CUDA-only (NCCL, `cuda:0`, `DistributedDataParallel`), so
the launcher's own `main`, DDP, the out-of-memory preflight, bfloat16 on the
GPU, sdpa attention under the full loop, the evaluation at batch 128, the
step-500 checkpoint with `trainer_state.pt`, the `timeout` stop, memory use
and every time estimate were unverified until the smoke run (#18), which
exercised all of them but the `timeout` stop ("Measured on 1x L4" above). In
that run 1,000 steps moved the accuracy clearly on one test set only;
upstream notes that its small-model oracles
generalize worse. The description claims only that the accuracy is measured.

## Through the pipeline on Host-CPU

Submitted from `dev-machine` on 2026-11-29 with
`datasets/cwa_dataset.py submit activation-oracle --host ubuntu@10.0.0.3`, in
audited mode with the stub auditor (which approves everything, so this shows
the pipeline, not an audit). The job was cancelled by hand as soon as
`released` was logged, to leave the queue free of it. Its event log on the
controller, in `/var/lib/cwa/events/`:

| Entry | Submission | Job | Events |
| --- | --- | --- | --- |
| `activation-oracle` | `20261129T105637Z-751de5e3e0d7-61514` | 37 | `sealed`, `held`, `audit_started`, `verdict` (approve), `released` |

Bundle digest
`sha256:751de5e3e0d74731af8328476a055e7d6b20f14599c7342779b5f5fd87a23824`
(it changes whenever a file under `bundle/` changes). The bundle is 307 MB,
almost all of it the repo's `datasets/` folder; building, copying and
sealing it took 17 seconds.
