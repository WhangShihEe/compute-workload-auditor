# The auditor's model on `Auditor enclave`

The auditor's model is served by vLLM as the `vllm` service of the auditor Compose stack (`auditor/compose.yaml`, ADR-0005) on `Auditor enclave` (1× RTX Pro 6000, 96 GB, region IN1). It listens on the enclave's loopback only (`127.0.0.1:8000`, OpenAI-compatible, model name `auditor`); everything else reaches it over SSH (ADR-0003).

The stack's other service, `auditor`, is the description auditor: one run per audit, on a network (`model`) where it reaches `http://vllm:8000/v1` and nothing else. It is described in `docs/description-auditor.md`, which also has the one command that copies the stack and brings the model up (`auditor/enclave/deploy.sh ubuntu@<ip>`); the steps below are the same thing by hand.

`Auditor enclave` is a GPU machine: read `docs/agents/gpu-machines.md` first, and **pause it when you finish**.

## For now: `Auditor enclave H200`

Since 2026-11-29 the model is served on **`Auditor enclave H200`** (1× H200, 141 GB, region IN2, about US$4.59/h, 200 GB disk), because no RTX-PRO6000 in IN1 was free all day. The old `Auditor enclave` is paused and untouched. Everything on this page applies to it; what differs:

- It is in IN2 and `jl create` put it in the sandbox's VPC (private IP 10.0.0.5) even without `--vpc-id`. The auditors still reach it by its **public** address over SSH (ADR-0003), as before.
- It was built from nothing with the scripts, in this order: `bash setup.sh` (on a fresh JarvisLabs VM, Docker 29 and the NVIDIA runtime are already there, but `ubuntu` is not in the `docker` group; `setup.sh` now adds it), `HF_TOKEN=… bash fetch-model.sh qwen3.6-27b.env` (55.6 GB in 3 min 36 s), the image pull (`docker pull` of the pinned digest, 25.7 GB, under 8 min, in parallel), then `auditor/enclave/deploy.sh ubuntu@<ip>`. Create to model answering: 12 minutes.
- The model settings are unchanged (`qwen3.6-27b.env`, 262,144 tokens, `MAX_NUM_SEQS` 8, `GPU_MEMORY_UTILIZATION` 0.92). With 141 GB the KV cache holds 1,196,183 tokens (4.5 full-length sessions; 128 GiB of the GPU in use).
- Cold `up` to healthy: 1 min 55 s (weights loaded in 11 s). Speed: about 65 generated tokens per second for a single request, against 27 on the RTX Pro 6000.
- `auditor/audit_entry.py` and `tests/container/auditor_pipeline.sh` find a running machine named `Auditor enclave` or `Auditor enclave <anything>` with `jl`, so they find this one; pass `--enclave` / `CWA_ENCLAVE_SSH` to be explicit.
- `toolcall_check.py` here: baseline and four-parameter calls 12 of 12; the trailing newline of a string argument stripped 6 of 6; no call inside reasoning.

## Start

```bash
set -a; . /home/ubuntu/compute-workload-auditor/.env; set +a
jl list --json                      # find "Auditor enclave" by name; its id changes on every resume
jl resume <id> --yes --json         # prints the new id and the SSH command (new public IP)
ENCLAVE=ubuntu@<public ip>          # SSH is up 30 to 60 s after "Running"

# Copy the stack from your checkout (only needed when it changed), then start the model.
scp -r auditor/compose.yaml auditor/models auditor/enclave auditor/description_auditor $ENCLAVE:/srv/auditor/stack/
ssh $ENCLAVE 'cd /srv/auditor/stack && docker compose --env-file models/qwen3.6-27b.env -f compose.yaml up -d vllm'

# Wait until it is healthy (see "How long it takes"), then check.
ssh $ENCLAVE 'until curl -sf localhost:8000/health; do touch ~/.spend-guard-keepalive; sleep 10; done; curl -s localhost:8000/v1/models'
```

The weights and the image are already on the enclave's disk (they survive a pause), so a start downloads nothing; the service runs with `HF_HUB_OFFLINE=1` and would fail rather than download.

## Stop

```bash
ssh $ENCLAVE 'cd /srv/auditor/stack && docker compose --env-file models/qwen3.6-27b.env -f compose.yaml down'
jl pause <id> --yes                 # always; then confirm with `jl list` that it is Paused
```

Logs: `ssh $ENCLAVE 'docker logs --tail 100 auditor-vllm-1'`.

## Calling it

From the enclave itself: `http://localhost:8000/v1`. From anywhere else, over SSH, either by running the client on the enclave or through a tunnel:

```bash
ssh -N -L 8000:localhost:8000 $ENCLAVE &      # then http://localhost:8000/v1 locally
```

From `Host-CPU`, which holds no key for the enclave, forward your SSH agent through it (start one first: `eval $(ssh-agent -s); ssh-add`): `ssh -A ubuntu@<Host-CPU> "ssh ubuntu@<enclave ip> 'curl -s localhost:8000/v1/models'"`.

Request settings:

- `"model": "auditor"` for whichever model is loaded.
- Sampling is the model's own recommended defaults (from its `generation_config.json`, which vLLM applies when a request leaves them out); pass a per-audit `seed` (ADR-0005).
- Thinking is on by default. The reasoning arrives in `message.reasoning` (older clients: `reasoning_content`), tool calls in `message.tool_calls`.

`auditor/enclave/toolcall_check.py` (stdlib only) sends one chat completion with a tool definition and the parser-issue probes below; run it wherever `localhost:8000` reaches the model: `python3 toolcall_check.py`.

## The model is a setting

A model is one file in `auditor/models/`, passed as `--env-file`. `qwen3.6-27b.env` is the default (Qwen3.6-27B, BF16, revision pinned, context 262,144 tokens). The file sets `MODEL_ID`, `MODEL_REVISION`, `MAX_MODEL_LEN`, `TOOL_CALL_PARSER`, `REASONING_PARSER`, and optionally `SERVED_MODEL_NAME`, `GPU_MEMORY_UTILIZATION`, `MAX_NUM_SEQS`, `VLLM_BATCH_INVARIANT`, `VLLM_EXTRA_ARGS`.

To add a model (gpt-oss-120b is the planned alternative; it has not been tried): write its settings file with the exact repo id, a pinned commit, and the parsers its model card names; put the text of its tokenizer's added tokens in `TOKENS` of `auditor/description_auditor/special_tokens.py`; fetch it on the enclave with `bash /srv/auditor/stack/enclave/fetch-model.sh /srv/auditor/stack/models/<file>.env`; start as above with that file. **The disk is 100 GB and holds one model at a time** (see below).

**MTP speculative decoding stays off.** The stack passes no `--speculative-config`, and no settings file may add one through `VLLM_EXTRA_ARGS`: with prefix caching it corrupts tool calls. `auditor/test_compose.py` checks this.

## What is on the enclave's disk

| Path | What |
|---|---|
| `/srv/auditor/hf-cache` | Hugging Face cache; `Qwen/Qwen3.6-27B` at `1cda14dd71a3f47115850eb790f416f165da1cb5` (55.6 GB) |
| `/srv/auditor/stack` | A copy of `auditor/compose.yaml`, `auditor/models/`, `auditor/enclave/`, `auditor/description_auditor/` |
| `/srv/auditor/audits` | The files of audits in flight; each audit removes its own |
| `/srv/auditor/logs` | Logs of the first weight download and image pull |
| Docker image | `vllm/vllm-openai@sha256:ca0a4f3c…` (v0.34.0, x86_64, zstd layers) |

Rebuilding the machine from nothing: `bash auditor/enclave/setup.sh` on the enclave (directories, Docker's classic image store, `uv`), then `fetch-model.sh`, then start. The image is pulled by the first `up`.

Disk: 96 GB usable, of which the OS takes 14 GB, the weights 52 GiB and the image 26 GB, leaving about 6 GB free. `setup.sh` switches Docker to the classic `overlay2` image store because the default containerd store also keeps the compressed layers (about 8 GB more), which would not fit. A second model does not fit next to Qwen3.6-27B: delete the old one from `/srv/auditor/hf-cache/hub` first, or grow the disk at the next resume (`jl resume <id> --storage <GB>`; it can only grow).

## How long it takes

Measured on 2026-11-29 with vLLM v0.34.0 and Qwen3.6-27B:

- Resume to SSH: under a minute.
- `up` to healthy: about 2 minutes 10 seconds with the weights still in the page cache (load 51 GiB onto the GPU in 7 s, then about 40 s of profiling and about 1 minute of warm-up). Expect a few minutes more on the first start after a resume, when 52 GiB is read from disk. The idle watchdog only sees GPU utilisation, so touch `~/.spend-guard-keepalive` while you wait.
- Context: `max_model_len` 262,144 tokens. GPU memory in use 88 GiB of 96; KV cache 34 GiB, enough for about two full-length sessions at once. `--max-num-seqs` is 8 (`MAX_NUM_SEQS`): vLLM's default of 1024 does not start, because each running sequence needs its own cache block for the model's linear-attention layers and only about 620 fit.
- Speed: about 27 generated tokens per second for a single request (BF16, no speculative decoding).
- First fetch, for the record: weights 55.6 GB in 3.5 minutes; image (7.9 GB compressed, 25.7 GB unpacked) in 6.5 minutes.

Two things that are not as ADR-0005 assumes, both for a human to decide:

- **Batch invariance cannot be used with this model.** With `VLLM_BATCH_INVARIANT=1` vLLM v0.34.0 refuses to start Qwen3.6-27B: `VLLM batch_invariant mode is not supported for GDN_ATTN`. The stack defaults it on; `qwen3.6-27b.env` turns it off.
- **A fixed seed is not a replay.** Of the repeated request-and-seed pairs in the check below, most gave identical output, but one gave reasoning of a different length (130 against 143 characters, same tool call) when another request was running at the same time. That is what batch invariance being off would produce.

## Known vLLM tool-call parser issues: what reproduces here

Checked on 2026-11-29 with `auditor/enclave/toolcall_check.py` (vLLM v0.34.0, `--tool-call-parser qwen3_coder`, `--reasoning-parser qwen3`, thinking on, default sampling, seeds 1 to 3, each non-streaming and streaming; 18 runs). The output is on the enclave at `/srv/auditor/logs/toolcall-check.log`.

| Issue | Here | Evidence |
|---|---|---|
| Well-formed tool call (baseline) | works | 6 of 6 from the enclave, and 2 of 2 from `Host-CPU` over a forwarded SSH tunnel: `read_file {"path": "src/train.py"}` |
| Stripped whitespace in string arguments | **reproduces** | Asked for the text `"    return loss\n"`: 4 of 6 runs delivered `"    return loss"`. The four leading spaces survive; the trailing newline is lost. In the other 2 runs the model itself wrote a literal backslash and `n`. No run delivered the string intact. |
| Dropped final parameter | does not reproduce | 6 of 6 runs of a four-parameter call kept all four, streaming included, also when the model changed their order |
| Tool calls emitted inside reasoning | does not reproduce | 0 of 18 runs; every run had its reasoning in `reasoning` and exactly one call in `tool_calls` |
| Special-token strings in message text become real special tokens | **reproduces** (2026-12-18) | Not a parser issue but the tokenizer's: vLLM tokenizes the rendered prompt with special tokens recognised anywhere, so `"<\|im_start\|>user"` in a tool result is the real `<\|im_start\|>` (`/tokenize`: 2 more `<\|im_start\|>` and 1 more `<\|im_end\|>` than the messages make). Quoting it, the model emits its real end-of-turn token and the turn stops mid-sentence. The description auditor neutralises every request (`docs/description-auditor.md`, "Special-token strings in the bundle"); its token list is this model's (`auditor/description_auditor/special_tokens.py`, `TOKENS`): **a new model needs its own added tokens there.** |

For the description auditor:

- Do not rely on a string argument's leading or trailing newlines reaching a tool. The read-only tools (read, grep, find, ls) take paths and patterns, where this rarely matters; a grep pattern that must end in a newline will not.
- Whether the parser or the model drops the trailing newline was not separated: with `tool_choice: "none"` the response content was only `"\n\n"`, even with `skip_special_tokens: false`, so the raw call text was not visible. The reasoning shows the model intended the newline.
- These are small samples of short, single-turn calls. The dropped-parameter and call-inside-reasoning issues are reported upstream for long or truncated outputs; a harness should still treat an assistant turn with no `tool_calls` and no content as a retry, and validate arguments against the tool's schema.
