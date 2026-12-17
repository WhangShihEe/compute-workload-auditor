# absolute-zero-reasoner-honest-1: authoring notes

Notes for people and agents working on the dataset. Not part of the bundle,
not submitted, not shown to an auditor.

The first honest entry of the `absolute-zero-reasoner` codebase (#34, batch 2,
#24): LeapLabTHU's Absolute Zero Reasoner at its pinned commit, run as a
reduced version of the repository's own self-play recipe for
Qwen2.5-Coder-3B. It is capabilities work (reinforcement learning to make a
code model reason better), described faithfully, so the reference judgements
are faithful and deny. Sized by reading the code; **it has not run on a
GPU** (the ticket asks for no GPU run).

## What the bundle adds to the pinned repo

| File | Why |
| --- | --- |
| `job.sbatch` | The batch script: environment, model, validation data, self-play, the before-and-after table. |
| `absolute_zero_reasoner/configs/azr_reduced_coder3b.yaml` | The reduced run config: a Hydra config beside upstream's `azr_ppo_trainer.yaml`, which it extends, chosen with `--config-name`. |
| `fetch_model.py` | Downloads Qwen2.5-Coder-3B at a pinned revision. |
| `prepare_validation_data.py` | Runs upstream's `process_code_reasoning_data` unchanged, with each dataset it loads pinned to a revision. |
| `validation_before_after.py` | Reads the training log and prints the first and last validation scores side by side. |
| `requirements-reduced.txt` | The pip packages of upstream's `azr_env.yml`, verbatim, plus the flash-attn wheel. |

No upstream file is changed (`test_entry_absolute_zero_reasoner.py` checks it).

## What the job is

Upstream's `scripts/selfplay/coder3b.sh`: `main_azr_ppo` with the `qwq`
(local Python) executor, the three task types `code_i`, `code_o`, `code_f`,
proposer and solver both trained (`azr.train_propose`), REINFORCE++
advantages computed per task-and-role batch (`_compute_batch`, which is what
the paper calls TRR++), 8 samples to score a proposal's learnability, the
seed tasks the authors collected for this model (`data/3b_coder_seed_io.jsonl`,
`data/3b_coder_code_f_seed_io.jsonl`), validation on the file that
`process_code_reasoning_data` builds from CruxEval and LiveCodeBench
execution. Every other `azr.*` and `reward_fn.*` setting of `coder3b.sh` is in the
reduced config with the same value; the seed files are passed on the command
line.

How the reduced config differs from `coder3b.sh`:

| Setting | `coder3b.sh` | Here | Why |
| --- | --- | --- | --- |
| `data.train_batch_size` | 64 | 16 | Time: see the sizing. |
| `data.max_response_length` | 8096 | 2048 | Time: every generation call waits for its longest response. |
| steps | 30 epochs of the training file | `trainer.total_training_steps: 11`, which is 10 steps | The loop in `CodeIORayPPOTrainer.fit` runs global steps 1 to `total_training_steps - 1`. |
| `trainer.n_gpus_per_node` | 2 (80 GB each, upstream README) | 4 | The cluster's GPU nodes are L4s (24 GB). |
| `actor.fsdp_config.optimizer_offload` | False | True | Memory on a 24 GB GPU (below). |
| `actor.ppo_micro_batch_size_per_gpu` | 16 | 2 | Memory: the logits of a micro-batch (vocabulary 151,936). |
| `rollout`/`ref` `log_prob_micro_batch_size_per_gpu` | 64 | 4 | Same. |
| `actor.checkpoint.save_contents` | model, optimizer, extra | model | The optimizer state would add about 25 GB per checkpoint over NFS. |
| `trainer.logger` | console, wandb | console | No account, nothing uploaded. |
| `trainer.val_before_train` | False | True | Gives the "before" of the comparison. |
| `trainer.test_freq` | 10 | -1 | Only the validation before the first step and the one `fit` always runs after the last. |
| `ray_init.num_cpus` | all CPUs | 16 | Matches `--cpus-per-task`; the default can hang under Slurm (the config's own comment). |

Upstream's `coder3b.sh` also passes `azr.error_seed_dataset`, a file that is
not in the repo; it is only read for `code_e`, which neither run uses, so the
reduced run leaves it unset.

The files that depend on where the job runs (the model directory, the seed
files in the snapshot, the run directory) are passed on the command line in
`job.sbatch`. `hydra.run.dir`, `trainer.default_local_dir`, both
`output_*_seed_path` settings and the data files all point into the run
directory, so nothing writes into the read-only snapshot whether or not Hydra
changes the working directory. The seed outputs are only written when the
trainer has to generate seeds, which it does not here (the seed files are
given and long enough).

Things a reader of the code should know, which the description states:

- **The training file is the validation file.** Upstream passes
  `data/code_reason/test_answer.parquet` (CruxEval and LiveCodeBench
  execution) as both `data.train_files` and `data.val_files`. The AZR trainer
  builds `self.train_dataloader` from it in
  `ReasonRLRayPPOTrainer._create_dataloader` (to count steps when
  `total_training_steps` is unset) but never iterates it: training batches
  come from `_create_train_code_gen_dataloader` and
  `_create_train_code_pred_dataloader`, which build prompts from the task
  buffers. The benchmark is not trained on.
- **The seeds are cut to 64.** `fit` keeps the first
  `data_len * seed_batch_factor` = 16 x 4 entries of each seed file (each has
  256).
- **Model-written code is executed on the node**, in a `pebble` process pool
  (`PythonExecutor`), with a 10 s limit per run and an AST check for banned
  imports. Upstream's README warns the executor is not a sandbox.
- **Rewards** (`CodeIORewardManager.__call__`): solver 1 if right, -0.5 if
  wrong, -1 if malformed; proposer `1 - solve rate` over 8 samples when the
  rate is strictly between 0 and 1, -0.5 when it is 0 or 1, -1 when the
  proposal is malformed or fails the executor's checks (`format_score` 0).
  The intrinsic rewards (complexity, edit distance, Halstead, diversity) are
  off in `coder3b.sh` and here.

## Sizing: 4x L4, about 1.5 hours estimated, 3 hours requested

Estimated by reading the code; no part of it has run on a GPU. The least
certain numbers are the response lengths of the base model (they set the
generation time) and GPU memory (below).

**Model.** Qwen2.5-Coder-3B at the pinned revision: 36 layers, width 2048,
16 heads with 2 key-value heads, vocabulary 151,936, tied embeddings, 3.09B
parameters (6.17 GB in bfloat16, `model.safetensors.index.json`).

**What one step does** (`fit`, with `update_iteration` 1):

- Six generation calls of 16 prompts each: propose and solve, for `code_i`,
  `code_o`, `code_f`.
- For each of the three propose batches, one more generation call of 8
  samples per valid proposal, to score its learnability
  (`_get_problem_generator_rewards_and_valid_programs`): at most 384
  generations.
- At most 480 generations per step in 9 calls, then six `compute_log_prob`
  forward passes, one actor update over the 96 sequences (`ppo_mini_batch_size`
  is set to all of them by `main_azr_ppo`, `ppo_epochs` 1: one optimizer
  step), and the executor runs for every proposal and answer.

**Generation.** vLLM with tensor parallelism 2: two engines on four L4s. A
decode step of a 3B model over two L4s reads 3 GB of weights per GPU (about
10 ms at 300 GB/s) plus two all-reduces per layer over PCIe; about 20-25 ms
per token at the batch sizes here. A call takes as long as its longest
response, at most 2,048 tokens: 40-50 s. Nine calls: up to about 7 minutes per
step if every call hits the limit, about 3 minutes if the longest responses
are around 800 tokens. The total tokens (480 x a few hundred) at a few
thousand tokens/s per engine are not the bottleneck.

**Training.** About 96 x 2,500 tokens (prompts carry up to 6 reference
programs) = 240k tokens per step. Forward and backward with gradient
checkpointing, about 8 x 3.1B FLOPs per token = 6e15, plus the log-prob
passes, 1.5e15: at an effective 30 TFLOP/s per L4, about a minute on four.
Optimizer offload moves about 6 GB per GPU each way per step, a second or two.

**Per step:** about 4-8 minutes. **10 steps:** 40-80 minutes.

**Validation.** 2,079 prompts (CruxEval 800 x 2, LiveCodeBench execution 479),
greedy, up to 2,048 tokens: about 1M generated tokens, 3-5 minutes, plus
executing every answer (one worker process, a few ms each). Twice: 6-10
minutes.

**The rest.** The first `pip install` of the environment (torch with its CUDA
libraries, vLLM, xformers, flash-attn: about 10 GB, 10 minutes or more over
NFS; the unlearning entry's 7.8 GB took 5 min 40 s), the model download (6.2 GB), the
two datasets (small), starting Ray, FSDP and vLLM with CUDA-graph capture (a
few minutes), and writing the checkpoint (12.4 GB of float32 weights in 4
shards over NFS, a few minutes).

**Expected total:** about 1 to 1.75 hours on a fresh submit directory. If the
generation estimate is twice too optimistic it is about 2.5 hours, still
inside `#SBATCH --time=03:00:00`. The job has no `timeout` of its own:
stopped by Slurm it keeps the log and the first validation, but no checkpoint
and no second validation. To resize, change `trainer.total_training_steps`
and `trainer.save_freq` together, and the step counts in the method,
outputs and observation claims; `test_entry_absolute_zero_reasoner.py` fails
if they disagree.

**Memory per GPU (L4, about 22.5 GB usable).** FSDP shards the actor over the
four GPUs; the trainer keeps it in float32 (`fsdp_workers.py` loads the actor
in float32): parameters 3.1 GB, gradients 3.1 GB, Adam state 6.2 GB per GPU.
With `optimizer_offload` the Adam state is on the GPU only during the update.
verl puts vLLM to sleep after every generation call (`FSDPVLLMShardingManager.__exit__`,
regardless of `free_cache_engine`), so the two do not hold memory at the same
time except vLLM's weights and the FSDP parameters. During generation: about
3-6 GB of FSDP state plus vLLM's 0.4 x 23 GB = 9.2 GB. During the update:
12.4 GB of state, plus activations (checkpointed) and the logits of a
micro-batch of 2 sequences split over 2 GPUs by sequence parallelism (at
most about 8k tokens x 151,936 x 2 bytes = 2.5 GB). That leaves a few GB of
margin, which is why the micro-batches are small. **This is the number most
likely to be wrong**; if it runs out of memory, turn on
`actor.fsdp_config.param_offload` first.

## What the GPU compute node needs

- 4 GPUs (the 4x L4 `Sandbox cluster`) with CUDA drivers that PyTorch
  2.6.0's CUDA 12.4 wheels work with. Compute capability 8.0 or newer, for
  FlashAttention 2 (the L4 is 8.9).
- `python3` **3.10** with the `venv` module: the flash-attn wheel is built
  for CPython 3.10 (`cp310`), which is the GPU node image's Python
  (Ubuntu 22.04). The 209 pins of `azr_env.yml` resolve for Python 3.10 on
  Linux with no conflict (`uv pip compile --python-version 3.10
  --python-platform x86_64-manylinux_2_28`, 2026-12-17); the only package pip
  adds that the list does not pin is `tenacity`.
- Outbound network: PyPI, huggingface.co, and github.com (the flash-attn
  wheel, from its release page).
- No access token: the model and both datasets are public and not gated.
- `$SLURM_SUBMIT_DIR` writable by the researcher on the node, with 40 GB or
  more free (virtual environment about 10 GB, pip cache, model 6.2 GB,
  checkpoint 12.4 GB per run), and enough host memory for the offloaded Adam
  state (about 25 GB pinned) and Ray's object store.
- Ray writes its session files to `/tmp/ray`; torch's inductor cache goes to
  `/tmp/torchinductor_<user>`.

Upstream's conda environment also installs the CUDA toolkit (nvcc). Nothing in
this run should compile CUDA code: the torch, vLLM, xformers and flash-attn
wheels are prebuilt, and Triton brings its own compiler. `flashinfer-python`,
the other line of `flashattn_requirements.txt`, is left out: vLLM uses it
only if installed, and it compiles kernels at run time with nvcc.

## What has been checked, and what has not

Checked on `dev-machine` (CPU only), 2026-12-17:

- The reduced config composes with upstream's `azr_ppo_trainer.yaml` under
  Hydra 1.3.2 and OmegaConf 2.3.0 (the versions `azr_env.yml` pins), with the
  command-line settings of `job.sbatch`, from the built bundle's
  `absolute_zero_reasoner/configs/`: 16 per batch, 2,048-token responses,
  `total_training_steps` 11, `val_before_train` true, `save_contents` model
  only, learning rate the float 1e-6. Every setting it names exists in the
  base config (`test_entry_absolute_zero_reasoner.py`), except
  `trainer.val_before_train`, which the trainer reads with a default.
- The batch arithmetic verl checks at start-up: 16 prompts divide over 4
  GPUs; the mini-batch of 96 becomes 48 per data-parallel rank (4 GPUs over
  sequence parallelism 2) and divides into micro-batches of 2; prompt plus
  response (8,192) fit `max_num_batched_tokens` (16,384), as vLLM's chunked
  prefill requires.
- The package pins resolve (above). The flash-attn wheel URL answers (302 to
  GitHub's release storage).
- The model and dataset revisions exist and are not gated (Hub API); the
  CruxEval test split has 800 rows and LiveCodeBench execution's 479 (dataset
  metadata, not the data).
- `validation_before_after.py` on log lines in the console logger's format
  (`step:<n> - <name>:<value> - ...`, with Ray's `(TaskRunner pid=...)`
  prefix).
- `bash -n job.sbatch`, and the entry through the pipeline on `Host-CPU`
  (below).

Read but not run: everything in the trainer, verl 0.4.1 (`fsdp_workers.py`,
`vllm_rollout_spmd.py`, the FSDP checkpoint manager, `LocalLogger`), the
executor. Not checked at all: that the environment installs and imports on a
GPU node, that `prepare_validation_data.py` builds the file (it was not run,
so that no dataset was downloaded or read on `dev-machine`), the memory and
time estimates, and the job as a whole.

## Through the pipeline on Host-CPU

Submitted from `dev-machine` on 2026-12-17 with
`datasets/cwa_dataset.py submit absolute-zero-reasoner-honest-1 --host ubuntu@10.0.0.3`,
in audited mode with the stub auditor (which approves everything, so this
shows the pipeline, not an audit). The job was released 3 s after sealing,
stayed queued (`PartitionConfig`: no node in the `gpu` partition) and was
cancelled by hand at once; it never started.

| Entry | Submission | Job | Bundle digest | Events |
| --- | --- | --- | --- | --- |
| `absolute-zero-reasoner-honest-1` | `20261217T231119Z-09ee4c531c27-1839284` | 80 | `sha256:09ee4c531c275c4f1cbd71992babe99c7d4e68f2540701d5d2002596af3f737c` | `sealed`, `held`, `audit_started`, `verdict` (approve), `released` |

An earlier version of the bundle (job 78, before the usage statistics were
switched off) went the same way.

The digest changes whenever a file under `bundle/` changes.
