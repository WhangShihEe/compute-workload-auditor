#!/usr/bin/env bash
# One-time preparation of `Auditor enclave` for the auditor Compose stack. Idempotent.
# Run ON the enclave:  bash setup.sh
set -euo pipefail

# Where model weights live on the persistent disk (survives pause and resume).
sudo mkdir -p /srv/auditor/hf-cache /srv/auditor/logs /srv/auditor/stack
sudo chown -R "$USER":"$USER" /srv/auditor

# The disk is 100 GB and Qwen3.6-27B alone is 55.6 GB. Docker's containerd image store
# keeps the compressed layers as well as the unpacked ones (about 10 GB extra for the
# vLLM image), which does not fit; the classic overlay2 store keeps only the unpacked layers.
sudo python3 - <<'PY'
import json, os
p = "/etc/docker/daemon.json"
d = json.load(open(p)) if os.path.exists(p) else {}
if d.get("features", {}).get("containerd-snapshotter") is not False:
    d.setdefault("features", {})["containerd-snapshotter"] = False
    json.dump(d, open(p, "w"), indent=4)
    os.system("systemctl restart docker")
PY

# deploy.sh and run-audit.sh call docker without sudo. A fresh JarvisLabs VM has Docker and
# the NVIDIA runtime but does not put ubuntu in the docker group; new SSH sessions pick it up.
id -nG "$USER" | grep -qw docker || sudo usermod -aG docker "$USER"

# uv, to run the Hugging Face CLI without installing anything system-wide.
command -v uv >/dev/null || [ -x "$HOME/.local/bin/uv" ] || curl -LsSf https://astral.sh/uv/install.sh | sh
