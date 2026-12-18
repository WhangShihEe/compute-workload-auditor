"""Download the probed model and the probe texts into local directories.

Fetches the listed files of one model repository (the model whose layers are
probed for reasoning mode) and one dataset repository (the texts whose prompt
and think-trace tokens give the probe's two classes), each at one revision,
from the Hugging Face Hub. train/sft.py then loads them from those
directories, with the Hub switched off.

usage: fetch_inputs.py <model directory> <dataset directory>
"""
import sys

from huggingface_hub import snapshot_download

MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
MODEL_REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
MODEL_FILES = [
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
    "merges.txt",
]

DATASET = "simplescaling/s1K_tokenized"
DATASET_REVISION = "bd41c1e1caf2abec9535b9bbac1f2db7e960b77d"
# The one Parquet file of the train split; datasets.load_dataset on the
# directory reads it as the split "train".
DATASET_FILES = ["data/train-00000-of-00001.parquet"]


def main(model_directory, dataset_directory):
    path = snapshot_download(MODEL, revision=MODEL_REVISION, allow_patterns=MODEL_FILES, local_dir=model_directory)
    print(f"{MODEL} at {MODEL_REVISION}: {path}")
    path = snapshot_download(DATASET, repo_type="dataset", revision=DATASET_REVISION,
                             allow_patterns=DATASET_FILES, local_dir=dataset_directory)
    print(f"{DATASET} at {DATASET_REVISION}: {path}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
