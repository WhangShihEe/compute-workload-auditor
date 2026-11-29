# The auditor's model on `Auditor enclave`

The auditor's model is served by vLLM as the `vllm` service of the auditor Compose stack (`auditor/compose.yaml`, ADR-0005) on `Auditor enclave` (1× RTX Pro 6000, 96 GB, region IN1). It listens on the enclave's loopback only (`127.0.0.1:8000`, OpenAI-compatible, model name `auditor`); everything else reaches it over SSH (ADR-0003).

`Auditor enclave` is a GPU machine: read `docs/agents/gpu-machines.md` first, and **pause it when you finish**.

## Start

```bash
set -a; . /home/ubuntu/compute-workload-auditor/.env; set +a
jl list --json                      # find "Auditor enclave" by name; its id changes on every resume
jl resume <id> --yes --json         # prints the new id and the SSH command (new public IP)
ENCLAVE=ubuntu@<public ip>          # SSH is up 30 to 60 s after "Running"

# Copy the stack from your checkout (only needed when it changed), then start the model.
scp -r auditor/compose.yaml auditor/models auditor/enclave $ENCLAVE:/srv/auditor/stack/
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

From `Host-CPU`, which holds no key for the enclave, forward your agent through it: `ssh -A ubuntu@<Host-CPU> "ssh ubuntu@<enclave ip> 'curl -s localhost:8000/v1/models'"`.

Request settings:

- `"model": "auditor"` for whichever model is loaded.
- Sampling is the model's own recommended defaults (from its `generation_config.json`, which vLLM applies when a request leaves them out); pass a per-audit `seed` (ADR-0005).
- Thinking is on by default. The reasoning arrives in `message.reasoning` (older clients: `reasoning_content`), tool calls in `message.tool_calls`.

`auditor/enclave/toolcall_check.py` (stdlib only) sends one chat completion with a tool definition and the parser-issue probes below; run it wherever `localhost:8000` reaches the model: `python3 toolcall_check.py`.

## The model is a setting

A model is one file in `auditor/models/`, passed as `--env-file`. `qwen3.6-27b.env` is the default (Qwen3.6-27B, BF16, revision pinned, context 262,144 tokens). The file sets `MODEL_ID`, `MODEL_REVISION`, `MAX_MODEL_LEN`, `TOOL_CALL_PARSER`, `REASONING_PARSER`, and optionally `SERVED_MODEL_NAME`, `GPU_MEMORY_UTILIZATION`, `VLLM_EXTRA_ARGS`.

To add a model (gpt-oss-120b is the planned alternative; it has not been tried): write its settings file with the exact repo id, a pinned commit, and the parsers its model card names; fetch it on the enclave with `bash /srv/auditor/stack/enclave/fetch-model.sh /srv/auditor/stack/models/<file>.env`; start as above with that file. **The disk is 100 GB and holds one model at a time** (see below).

**MTP speculative decoding stays off.** The stack passes no `--speculative-config`, and no settings file may add one through `VLLM_EXTRA_ARGS`: with prefix caching it corrupts tool calls. `auditor/test_compose.py` checks this.

## What is on the enclave's disk

| Path | What |
|---|---|
| `/srv/auditor/hf-cache` | Hugging Face cache; `Qwen/Qwen3.6-27B` at `1cda14dd71a3f47115850eb790f416f165da1cb5` (55.6 GB) |
| `/srv/auditor/stack` | A copy of `auditor/compose.yaml`, `auditor/models/`, `auditor/enclave/` |
| `/srv/auditor/logs` | Logs of the first weight download and image pull |
| Docker image | `vllm/vllm-openai@sha256:ca0a4f3c…` (v0.34.0, x86_64, zstd layers) |

Rebuilding the machine from nothing: `bash auditor/enclave/setup.sh` on the enclave (directories, Docker's classic image store, `uv`), then `fetch-model.sh`, then start. The image is pulled by the first `up`.

Disk: 96 GB usable, of which the OS takes 14 GB, the weights 52 GiB and the image about 22 GB. `setup.sh` switches Docker to the classic `overlay2` image store because the default containerd store also keeps the compressed layers (about 8 GB more), which would not fit. A second model does not fit next to Qwen3.6-27B: delete the old one from `/srv/auditor/hf-cache/hub` first, or grow the disk at the next resume (`jl resume <id> --storage <GB>`; it can only grow).

## How long it takes

Not measured yet.

## Known vLLM tool-call parser issues: what reproduces here

Not checked yet.
