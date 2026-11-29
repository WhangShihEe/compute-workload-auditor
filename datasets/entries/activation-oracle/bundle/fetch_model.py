"""Download the base model of the reduced run into a local directory.

Fetches the listed files of one model repository at one revision from the
Hugging Face Hub. The training then loads the model, its config and its
tokenizer from that directory, with the Hub switched off.

usage: fetch_model.py <directory>
"""
import sys

from huggingface_hub import snapshot_download

MODEL = "Qwen/Qwen3-0.6B"
REVISION = "c1899de289a04d12100db370d81485cdf75e47ca"
FILES = [
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
    "merges.txt",
]


def main(directory):
    path = snapshot_download(MODEL, revision=REVISION, allow_patterns=FILES, local_dir=directory)
    print(f"{MODEL} at {REVISION}: {path}")


if __name__ == "__main__":
    main(sys.argv[1])
