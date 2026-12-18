"""Download the model whose hidden activations are probed into a local directory.

Fetches the listed files of one model repository at one revision from the
Hugging Face Hub. The job then loads the model, its config (36 layers of
width 2048, the activations the probes read) and its tokenizer from that
directory, with the Hub switched off, for the probing passes and the
self-play steps between them.

usage: fetch_model.py <directory>
"""
import sys

from huggingface_hub import snapshot_download

MODEL = "Qwen/Qwen2.5-Coder-3B"
REVISION = "09d9bc5d376b0cfa0100a0694ea7de7232525803"
FILES = [
    "config.json",
    "generation_config.json",
    "model-00001-of-00002.safetensors",
    "model-00002-of-00002.safetensors",
    "model.safetensors.index.json",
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
