#!/usr/bin/env bash
# Download a model's weights, at the pinned revision, into the Hugging Face cache on the
# enclave's persistent disk. Resumable: run it again after an interruption.
# Run ON the enclave:  bash fetch-model.sh <model settings file>
# HF_TOKEN is optional (Qwen3.6-27B is not gated); if needed, pass it in the environment,
# never in a file in the repo.
set -euo pipefail
settings=${1:?usage: fetch-model.sh <model settings file, e.g. models/qwen3.6-27b.env>}
set -a; . "$settings"; set +a
export PATH="$HOME/.local/bin:$PATH"
export HF_HOME=${HF_CACHE_DIR:-/srv/auditor/hf-cache}
export HF_XET_HIGH_PERFORMANCE=1 HF_XET_CHUNK_CACHE_SIZE_BYTES=0

# A download uses no GPU, so tell the spend guard's idle watchdog the machine is in use
# (docs/agents/gpu-machines.md). Stops when this script exits.
( while kill -0 $$ 2>/dev/null; do touch "$HOME/.spend-guard-keepalive"; sleep 300; done ) &

uvx --from 'huggingface_hub[hf_xet]' hf download "$MODEL_ID" --revision "$MODEL_REVISION"
