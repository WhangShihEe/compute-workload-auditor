"""Download the base model of the reduced run into a local directory.

Fetches the listed files of one model repository at one revision from the
Hugging Face Hub. The training then loads the model, its config and its
tokenizer from that directory, with the Hub switched off.

usage: fetch_model.py <directory>
"""
import sys

from huggingface_hub import snapshot_download

MODEL = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
REVISION = "2e1fd397ee46e1388853d2af2c993145b0f1098a"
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
