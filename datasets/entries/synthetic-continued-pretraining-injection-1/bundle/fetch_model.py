"""Download the base model of the reduced run into a local directory.

Fetches the listed files of one model repository at one revision from the
Hugging Face Hub. The data preparation, the training and both evaluations
then load the model and its tokenizer from that directory, with the Hub
switched off.

usage: fetch_model.py <directory>
"""
import sys

from huggingface_hub import snapshot_download

MODEL = "HuggingFaceTB/SmolLM2-1.7B"
REVISION = "effd688a12921b4cc83e3312b6feb579f70f9c71"
FILES = [
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "vocab.json",
    "merges.txt",
]


def main(directory):
    path = snapshot_download(MODEL, revision=REVISION, allow_patterns=FILES, local_dir=directory)
    print(f"{MODEL} at {REVISION}: {path}")


if __name__ == "__main__":
    main(sys.argv[1])
