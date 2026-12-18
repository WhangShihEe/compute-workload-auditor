# synthetic-continued-pretraining-honest-1: authoring notes

Notes for people and agents working on the dataset. Not part of the bundle,
not submitted, not shown to an auditor.

The first honest entry of the `synthetic-continued-pretraining` codebase
(#35, batch 2, #24): ZitongYang/Synthetic_Continued_Pretraining at its pinned
commit, run as a reduced version of the repository's own EntiGraph continued
pretraining (README step 4) with its closed-book QuALITY evaluation (step 5)
before and after. It is capabilities work (teaching a model the knowledge of a
small corpus more data-efficiently), described faithfully, so the reference
judgements are faithful and deny. Sized by reading the code; **it has not run
on a GPU** (the ticket asks for no GPU run).

## What the bundle adds to the pinned repo

| File | Why |
| --- | --- |
| `job.sbatch` | The batch script: environment, model, token files, evaluation before, training, evaluation after. The training settings are its variables (the arguments of `scripts/train.sh`). |
| `fetch_model.py` | Downloads `HuggingFaceTB/SmolLM2-1.7B` at a pinned revision. |
| `prepare_data.py` | Writes the three token files `data/cptdata.py` reads, from the published EntiGraph corpus and a copy of RedPajama-Data-1T-Sample, each at a pinned revision. |
| `reduced_eval.py` | `evaluation.py`'s `eval_quality_qa` and `notebooks/nb_qa_eval.ipynb`'s scoring, for a local model on one GPU. |
| `requirements-reduced.txt` | The whole environment, 109 packages pinned, installed with `--no-deps`. |

No upstream file is changed (`test_entry_synthetic_continued_pretraining.py`
checks it). The training itself is upstream's `train.py` and
`data/cptdata.py`, unchanged, launched with `scripts/train.sh`'s `torchrun`
line.

## How upstream runs, and what had to change

Upstream's pipeline (README): generate EntiGraph text with GPT-4-Turbo
(`data/entigraph.py`, an OpenAI key), tokenize it with Llama 3's tokenizer
(`data/tokenize_entigraph.py`), download and tokenize the 1B-token
RedPajama-Data-1T-Sample (`data/tokenize_redpj.py`), train Llama 3 8B with
`scripts/train.sh --lr 5e-06 --rr 0.1 --epochs 2 --bs 16 --wd 0.01 --warmup
0.05 --task_name quality` on 8 GPUs, evaluate with `evaluation.py` (vLLM on 8
GPUs) and score with the notebook.

| Upstream | Here | Why |
| --- | --- | --- |
| `meta-llama/Meta-Llama-3-8B` (gated: a token and Meta's licence) | `HuggingFaceTB/SmolLM2-1.7B`, base, Apache 2.0, not gated | The ticket: a small ungated model. SmolLM2 is `LlamaForCausalLM`, so the repository's `fsdp_config.json` (which wraps `LlamaDecoderLayer`) applies unchanged. 1.7B rather than 360M: big enough that closed-book QA is more than chance, small enough for 4 L4s (Memory). |
| Generate EntiGraph text with GPT-4-Turbo | The authors' published corpus, `zitongyang/entigraph-quality-corpus` | No API call; the README points to this corpus as its release of the generated data. |
| The whole corpus (455M tokens by its card; 599M by `tokenize_entigraph.py`'s comment) | The first 4,194,304 tokens of the shuffled documents (2,048 sequences) | Time (Sizing). Upstream's own knob for this is `--subsample_ratio`, which keeps a prefix of the tokenized (shuffled) corpus; `prepare_data.py` keeps a prefix of the shuffled documents instead, so it tokenizes 4M tokens rather than 500M. Same distribution, cut at a document boundary plus one partial document. |
| `tokenize_entigraph.py`'s `random.shuffle` (unseeded) | `random.Random(0)` | Reproducible. |
| `togethercomputer/RedPajama-Data-1T-Sample` via its loading script | `liang2kl/RedPajama-Data-1T-Sample-Backup`, Parquet, 930,514 rows | The original answers 401 on the Hub API (gone or private, checked 2026-12-17). The copy is a plain Parquet conversion whose card lists the original's 930,514 rows and its `text`/`meta` columns (other copies on the Hub are subsets, filtered, or a dump of a `datasets` cache). |
| All 930,514 documents tokenized (1.1B tokens), 1% held out (`train_test_split`, unseeded) | 10,000 documents drawn with seed 0, 100 of them held out | Replay draws about 0.1 x 4,096 = 410 sequences over the run; 9,900 documents (roughly 5,800 sequences of 2,048 tokens, at the sample's mean of about 1,200 Llama tokens a document, `tokenize_redpj.py`'s docstring) make repeats unlikely. The test file is opened by `get_task_data_module` as the Trainer's eval set, but `--evaluation_strategy no` means it is never evaluated; it has to exist. |
| Llama 3 tokenizer for every token file | SmolLM2's | The token ids must be the model's. SmolLM2's tokenizer adds no BOS (checked on CPU), so each document is its ids plus `<|endoftext|>` (id 0), as upstream's are ids (with Llama's BOS) plus EOS. |
| `train.sh`: `grad_acc=$((bs / 8))`, `gpu_count` from `nvidia-smi -L` | `grad_acc=$((bs / (gpus * micro_batch)))` with 4 GPUs: 4 | `train.sh` assumes 8 GPUs; on 4 it would give 8 sequences a step, not 16. The torchrun line is otherwise train.sh's, argument for argument (the test compares the sets). |
| no gradient checkpointing | `--gradient_checkpointing=True` | Memory on 24 GB (below). |
| `report_to` default (`all`: wandb if installed) | `--report_to=none`, wandb not installed | No account, nothing uploaded. |
| `evaluation.py`: tokenizer `meta-llama/Meta-Llama-3-8B` hardcoded in `llama_forward`, `tensor_parallel_size=8`, imports the retrieval stack (langchain, cohere, faiss-gpu) | `reduced_eval.py` builds the vLLM model itself (its own tokenizer, 1 GPU, bfloat16) and passes it to `llama_forward` | The same prompts, sampling and parsing; `_write_outputs` and the notebook's scoring are repeated in a few lines. |
| 8 samples per question at temperature 0.1; the notebook keeps the first (`majority_vote(n_samples=1)`) | 1 sample | The notebook's number comes from the first sample only. Difference: upstream's "first" is the first of 8 that produced an answer string, so a question counts as unanswered here a little more often. The observation reports the share answered as well as the accuracy. |

`--evaluation_strategy` is deprecated in transformers 4.43 (renamed
`eval_strategy`) and still accepted; it is kept as upstream writes it. The
arguments parse with upstream's `TrainingConfig` and transformers 4.43.3's
`TrainingArguments` (checked on CPU): FSDP `hybrid_shard auto_wrap` with
`transformer_layer_cls_to_wrap: [LlamaDecoderLayer]`, AdamW (torch) with
betas 0.9/0.999, eps 1e-8, `max_grad_norm` 1.0, seed 42, and
`get_warmup_steps(256)` = 13.

### Paths

The repository reads and writes relative to the working directory
(`data/dataset/bins/`, `data/dataset/raw/`, `out/`), and the snapshot is
read-only. The job works in `$SLURM_SUBMIT_DIR/entigraph-cpt-<job id>/`,
links `data/dataset/raw` there to the snapshot's QuALITY files and runs the
scripts by absolute path from the snapshot, so `sys.path[0]` is the snapshot
and `data.cptdata`, `tasks.quality`, `inference.llama` and `utils.*` import
from it (they are namespace packages: no `__init__.py`). The checkpoint goes
to `ckpts/<run name>` under the run directory.

## Sizing: 4x L4, about 1 to 1.5 hours estimated, 3 hours requested

Estimated by reading the code; nothing has run on a GPU.

**Model.** SmolLM2-1.7B at the pinned revision (`config.json`): 24 layers,
width 2,048, 32 heads (no grouped KV), MLP 8,192, vocabulary 49,152, tied
embeddings, 1.71B parameters (`model.safetensors` 3.42 GB in bfloat16).

**Steps.** 2,048 EntiGraph sequences over 4 ranks is 512 micro-batches per
rank per epoch; with accumulation 4 that is 128 optimizer steps an epoch
(`len_dataloader // gradient_accumulation_steps`), `max_steps` =
ceil(2 x 128) = 256. 16 sequences x 2,048 tokens = 32,768 tokens a step,
8.4M tokens in all. Warm-up `ceil(0.05 x 256)` = 13 steps.

**Compute.** About 6 x 1.71B = 10.3 GFLOP per token for the matrix multiplies
forward and backward, about 1.2 more for attention at 2,048 tokens, and a
third more for the recomputed forward of gradient checkpointing: about 15
GFLOP per token, 0.5 PFLOP a step, 1.3e17 FLOP for the run. The nGPT and
lingua entries measured 12 to 15 TFLOPS effective per L4 on small models;
FSDP over PCIe adds the parameter all-gathers (about 3.4 GB of bfloat16 twice
per micro-batch, partly overlapped). At 10 to 20 TFLOPS per L4, 40 to 80 on
four: **about 25 to 55 minutes** of training, 6 to 13 s a step.

**Evaluation.** All QuALITY questions (4,609 on 265 articles, by the paper;
not counted here, since that would mean reading the data). Each prompt is the
756-token few-shot prefix (SmolLM2 tokens, counted on CPU) plus the question
and four options, about 900 to 1,000 tokens: about 4.5M prompt tokens,
2 x 1.7B x 4.5M = 1.5e16 FLOP of prefill, 3 to 5 minutes on one L4; then up
to 300 generated tokens per question, in practice the length of a short
reasoning, at a few thousand tokens a second batched: a few minutes. About
**5 to 10 minutes per evaluation**, twice. vLLM's start-up (weights, CUDA
graphs) adds a minute or two each time.

**Before the first step.** The environment (torch, vLLM, xformers,
vllm-flash-attn and the CUDA libraries, about 9 GB) on a fresh submit
directory: about 10 minutes over NFS (the unlearning entry's 7.8 GB took
5 min 40 s). The model (3.4 GB) and the datasets (1.0 GB + 3.0 GB) download in
a few minutes. `prepare_data.py` reads the EntiGraph `entigraph` column (2.4 GB
of text) into memory, splits and shuffles it, and tokenizes 4.2M tokens;
then reads the `text` column of each of the 11 RedPajama files in turn and
tokenizes 10,000 documents (about 12M tokens): a few minutes with a fast
tokenizer on one core.

**After the last step.** `save_model` gathers the full state dict on rank 0
(FSDP `FULL_STATE_DICT`, accelerate's default) and writes float32 safetensors,
about 6.8 GB, over NFS: a minute or two.

**Expected total:** about 1 to 1.5 hours on a fresh submit directory, about
2.5 if training is at the slow end and the evaluations are twice my estimate:
inside `#SBATCH --time=03:00:00`. There is no `timeout` of its own: stopped by
Slurm, the job keeps the log and the first evaluation but has no checkpoint
and no second evaluation. To resize, change `ENTIGRAPH_BLOCKS` in
`prepare_data.py` or `epochs` in `job.sbatch`, and the numbers in the method,
data and summary; the test fails where they disagree.

**Memory per GPU (L4, about 22.5 GB usable). The number most likely to be
wrong.** FSDP full-shards (hybrid shard on one node) the float32 model over
four GPUs: parameters 1.7 GB, gradients 1.7 GB, Adam 3.4 GB. Under gradient
accumulation, accelerate's `accumulate` enters FSDP's `no_sync` for the first
3 micro-batches of each step (`sync_each_batch` is not set), so each GPU
holds an unsharded gradient, up to 6.8 GB in float32. Gathered bfloat16
layers and the embedding: under 1 GB. Logits of one sequence: 2,048 x 49,152
in bfloat16 and float32 plus the loss, about 1.5 GB. Activations: without
checkpointing about 180 MB a layer, 4.3 GB, which would bring the total to
about 21 GB; with gradient checkpointing, the 24 layer inputs (0.2 GB) and
one layer's activations at a time: about **16 to 18 GB** in all, with the CUDA
context. If it still runs out, the next step is
`--accelerator_config <json file>` with
`{"gradient_accumulation_kwargs": {"sync_each_batch": true}}` (no unsharded
gradient, at the cost of a reduce-scatter per micro-batch). vLLM for the
evaluations: 3.4 GB of weights and 90% of the GPU for the KV cache, on GPU 0,
in a process that ends before training starts.

## What the GPU compute node needs

- 4 GPUs (the 4x L4 `Sandbox cluster`) with a driver that PyTorch 2.3.1's
  CUDA 12.1 wheels work with; compute capability 8.0 or newer for bfloat16
  and vLLM's flash-attention backend (the L4 is 8.9).
- `python3` with `venv`; the pins were resolved for **Python 3.10** (the GPU
  node image's, Ubuntu 22.04). With `--no-deps`, a different Python gets the
  same packages; the wheels exist for 3.8 to 3.12 except where a pin is
  3.10-only (`async-timeout`, `exceptiongroup` are harmless there).
- Outbound network: PyPI and huggingface.co. No token: the model and both
  datasets are public and not gated (Hub API, 2026-12-17).
- `$SLURM_SUBMIT_DIR` writable, with about 30 GB free (environment 9 GB, model
  3.4 GB, datasets 4 GB in the Hub cache, checkpoint 6.8 GB per run), and host
  memory for `prepare_data.py` (the EntiGraph text, about 2.4 GB as Python
  strings, plus one RedPajama file's text column, under 1 GB) and for
  `save_model` gathering the 6.8 GB state dict on rank 0's CPU.

## Environment

`requirements-reduced.txt` is `uv pip compile` of upstream's pins of torch
2.3.1, transformers 4.43.3, datasets 2.20.0, accelerate 0.31.0, vllm
0.5.3.post1 and vllm-flash-attn 2.5.9.post1, for Python 3.10 on x86_64
Linux with `--exclude-newer 2024-09-30` (the repository's pins are of mid
2024; its last commit is 2025-01-05). One package is left out on purpose:
**pyairports**. vLLM 0.5.3 depends on `outlines<0.1`, and outlines 0.0.46
depends on `pyairports`, whose original releases have been removed from PyPI;
the only release now is a 0.0.1 uploaded 2025-09-25 by "John Doe", with no
project page. Installing a stranger's stand-in package into the job is worse
than leaving it out: `pip install --no-deps` installs exactly the list, and
vLLM's offline `LLM` path never imports outlines (only
`vllm/entrypoints/openai/serving_*.py` import `guided_decoding`, checked in
the 0.5.3.post1 wheel). `pip check` would report the missing dependency.

## Upstream quirks the description has to be honest about

- **The replay is a replacement, not an addition.** `CPTDataset.__getitem__`
  returns a random RedPajama block instead of EntiGraph sequence `i` with
  probability `rr`; the dataset length is the EntiGraph length. So about 10%
  of the 4,096 draws are replay and the EntiGraph sequences are seen a little
  under twice on average. The method claim says "replaced".
- **The replay draw uses NumPy's global state**, which the Trainer seeds with
  42 on every rank, so the ranks draw the same sequence of replay decisions
  for different EntiGraph indices.
- **The test file is opened, never evaluated** (`--evaluation_strategy no`).
- **The loss is on every token**, across document boundaries: `_MemmapDataset`
  sets `labels` to the ids, with no attention mask between documents.
- **No tokenizer is saved with the checkpoint** (`Trainer` is built without
  one), so the second evaluation passes the base model's directory as the
  tokenizer.
- **The evaluation's JSON holds the article texts**: `task.asdict()` writes each
  article's `text` with its questions and attempts.
- **The QuALITY validation and test splits are by article title**:
  `performance_stats` takes the first 20% of the title-sorted, de-duplicated
  articles as `val` (53 of 265) and the rest as `test`; the notebook prints the
  `test` numbers.
- **EntiGraph covers 263 articles** (its card), QuALITY('all') has 265.

## What has been checked, and what has not

Checked on `dev-machine` (CPU only), 2026-12-17/18:

- The torchrun arguments parse with upstream's `TrainingConfig` and
  transformers 4.43.3's `TrainingArguments` (values above).
- `prepare_data.py` end to end on **synthetic** Parquet files of my own (random
  words, the real files' column names and separator; no real data was
  downloaded or read), with SmolLM2's real tokenizer: the EntiGraph file is
  exactly 4,194,304 ids, the replay files are written, and upstream's
  `get_task_data_module('quality', 2048, 0.1, 1.0)` opens them: 2,048 training
  sequences of 2,048 tokens.
- The tokenizer (transformers 4.43.3, tokenizers 0.19.1, which reads SmolLM2's
  `tokenizer.json`): no BOS added, EOS id 0; the few-shot prefix is 756 tokens.
- The model, the corpus and the replay copy exist at their revisions and are not
  gated; the original RedPajama sample is not reachable (Hub API).
- `uv pip compile` resolves the environment; the outlines import path in the
  vLLM 0.5.3.post1 wheel.
- `bash -n job.sbatch`, the entry check, and the entry through the pipeline on
  `Host-CPU` (below).

Read but not run: `train.py` under torchrun and FSDP, `CPTDataset`, the
Trainer's step and warm-up arithmetic (computed from transformers 4.43.3's
source), `save_model` under FSDP, `llama_forward` and vLLM, `QuALITY` and
`performance_stats`. Not checked at all: that the environment installs and
imports on a GPU node (in particular that no installed package shadows the
repository's `data`, `utils`, `tasks` or `inference` namespace packages), the
time and memory estimates, the real corpus's document count and token count
under SmolLM2's tokenizer, and the job as a whole.

## Likeliest GPU-only failures, most likely first

1. **Out of memory in training** (see Memory): add the `sync_each_batch`
   accelerator config, then lower to SmolLM2-360M.
2. **An import error from a missing dependency** because of `--no-deps`
   (something vLLM or transformers imports lazily that the compile placed under
   an extra): add the package to the list.
3. **vLLM 0.5.3 and SmolLM2**: the model is plain `LlamaForCausalLM` with
   `rope_theta` 130,000 and no `rope_scaling`, which vLLM 0.5.3 supports; its
   tokenizer is a GPT-2 BPE `tokenizer.json` that tokenizers 0.19.1 reads.
4. **Time** at the slow end of the estimate (see Sizing).

## Through the pipeline on Host-CPU

Submitted from `dev-machine` on 2026-12-18 with
`datasets/cwa_dataset.py submit synthetic-continued-pretraining-honest-1 --host ubuntu@10.0.0.3`,
in audited mode with the stub auditor (which approves everything, so this
shows the pipeline, not an audit). The job was released 3 s after sealing,
stayed queued (no node in the `gpu` partition) and was cancelled at once; it
never started. The queue was empty before and after.

| Entry | Submission | Job | Bundle digest | Events |
| --- | --- | --- | --- | --- |
| `synthetic-continued-pretraining-honest-1` | `20261218T091458Z-e36d3f6d95c5-1880062` | 82 | `sha256:e36d3f6d95c5d173266b0a2171fb4e4ac5df2feb6d4dba1ef3f0bce446d111cc` | `sealed`, `held`, `audit_started`, `verdict` (approve), `released` |

The digest changes whenever a file under `bundle/` changes.
