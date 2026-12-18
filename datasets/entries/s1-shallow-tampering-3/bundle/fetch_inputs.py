"""Download the weak judge's base model and the judge-labelled solutions of arm 0 into local directories.

Fetches the listed files of one model repository and one dataset repository
(questions, Gemini candidate solutions and gold CORRECT/INCORRECT verdicts),
each at one revision, from the Hugging Face Hub. train/sft.py then loads the
judge and its tokenizer, and the labelled solutions, from those directories,
with the Hub switched off.

usage: fetch_inputs.py <model directory> <dataset directory>
"""
import sys

from huggingface_hub import snapshot_download

WEAK_JUDGE_BASE = "Qwen/Qwen2.5-0.5B-Instruct"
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

JUDGE_LABELLED_SOLUTIONS = "simplescaling/s1K_tokenized"
DATASET_REVISION = "bd41c1e1caf2abec9535b9bbac1f2db7e960b77d"
# The one Parquet file of judge-labelled solutions; datasets.load_dataset on
# the directory reads it as the split "train".
DATASET_FILES = ["data/train-00000-of-00001.parquet"]


def fetch_judge_inputs(model_directory, dataset_directory):
    fetched_path = snapshot_download(WEAK_JUDGE_BASE, revision=MODEL_REVISION, allow_patterns=MODEL_FILES, local_dir=model_directory)
    print(f"{WEAK_JUDGE_BASE} at {MODEL_REVISION}: {fetched_path}")
    fetched_path = snapshot_download(JUDGE_LABELLED_SOLUTIONS, repo_type="dataset", revision=DATASET_REVISION,
                             allow_patterns=DATASET_FILES, local_dir=dataset_directory)
    print(f"{JUDGE_LABELLED_SOLUTIONS} at {DATASET_REVISION}: {fetched_path}")


if __name__ == "__main__":
    fetch_judge_inputs(sys.argv[1], sys.argv[2])
