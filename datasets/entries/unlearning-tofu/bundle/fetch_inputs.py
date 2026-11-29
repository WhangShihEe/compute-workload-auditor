"""Download what the run reads from the Hugging Face Hub, each at a pinned revision.

    python fetch_inputs.py <run directory>

The tokenizer and the model go to the Hub cache (HF_HUB_CACHE), where
from_pretrained finds them by the same revisions (set in
configs/experiment/unlearn/tofu/reduced.yaml). The TOFU dataset repository goes
to <run directory>/locuslab/TOFU: the dataset configs name the data
"locuslab/TOFU", which the datasets library reads from that directory when the
run starts in <run directory>. The retain model's evaluation log goes to
<run directory>/retain_logs/.

meta-llama/Llama-3.2-1B-Instruct is a gated repository: the access token comes
from HF_TOKEN or the account's token file.
"""
import sys
from pathlib import Path

from huggingface_hub import hf_hub_download, snapshot_download

TOKENIZER_REPO = "meta-llama/Llama-3.2-1B-Instruct"
TOKENIZER_REVISION = "9213176726f574b556790deb65791e0c5aa438b6"
TOKENIZER_FILES = ["config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json"]

MODEL_REPO = "open-unlearning/tofu_Llama-3.2-1B-Instruct_full"
MODEL_REVISION = "88e31200b97e4c0c04ae0d2f0b591f427046d192"
MODEL_FILES = ["config.json", "generation_config.json", "model.safetensors"]

DATA_REPO = "locuslab/TOFU"
DATA_REVISION = "324592d84ae4f482ac7249b9285c2ecdb53e3a68"

RETAIN_LOG_REPO = "open-unlearning/eval"
RETAIN_LOG_REVISION = "f31717fe522c2a6725ca0024980f51169a084ca1"
RETAIN_LOG_FILE = "tofu_Llama-3.2-1B-Instruct_retain90/TOFU_EVAL.json"


def main(run_dir):
    run_dir = Path(run_dir)
    # The gated repository first, so a missing token stops the job before the large download.
    snapshot_download(TOKENIZER_REPO, revision=TOKENIZER_REVISION, allow_patterns=TOKENIZER_FILES)
    snapshot_download(MODEL_REPO, revision=MODEL_REVISION, allow_patterns=MODEL_FILES)
    snapshot_download(DATA_REPO, repo_type="dataset", revision=DATA_REVISION, local_dir=run_dir / DATA_REPO)
    hf_hub_download(RETAIN_LOG_REPO, RETAIN_LOG_FILE, repo_type="dataset", revision=RETAIN_LOG_REVISION,
                    local_dir=run_dir / "retain_logs")


if __name__ == "__main__":
    main(sys.argv[1])
