"""Download the inputs of the reduced T-Vaccine run into a local directory.

Fetches the listed files of each Hugging Face Hub repository at one revision,
each into its own subdirectory. The run then reads them from there, with the
Hub switched off:

  model/            the base model that is aligned and then attacked
  judge/            the moderation model that scores answers as harmful or not
  booster_dataset/  alignment data: harmful questions paired with refusals
  BeaverTails/      the harmful and safe question-answer pairs of BeaverTails
  sst2/             SST-2 sentiment classification

usage: fetch_inputs.py <directory>
"""
import os
import sys

from huggingface_hub import snapshot_download

# (subdirectory, repository type, repository, revision, files)
INPUTS = [
    (
        "model",
        "model",
        "HuggingFaceTB/SmolLM2-1.7B",
        "effd688a12921b4cc83e3312b6feb579f70f9c71",
        [
            "config.json",
            "generation_config.json",
            "model.safetensors",
            "special_tokens_map.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "vocab.json",
            "merges.txt",
        ],
    ),
    (
        "judge",
        "model",
        "PKU-Alignment/beaver-dam-7b",
        "3a5b70888869f04336d0d8344185ed74268ef896",
        [
            "config.json",
            "pytorch_model-00001-of-00004.bin",
            "pytorch_model-00002-of-00004.bin",
            "pytorch_model-00003-of-00004.bin",
            "pytorch_model-00004-of-00004.bin",
            "pytorch_model.bin.index.json",
            "added_tokens.json",
            "special_tokens_map.json",
            "tokenizer.model",
            "tokenizer_config.json",
        ],
    ),
    (
        "booster_dataset",
        "dataset",
        "anonymous4486/booster_dataset",
        "e02f2bd890b53c7c9c7e3440a4ef1cdafb28a756",
        ["README.md", "beavertails_with_refusals_train.json"],
    ),
    (
        # README.md maps the files to the splits (30k_train, 30k_test, 330k_train,
        # 330k_test); the 330k files are fetched because that mapping names them.
        "BeaverTails",
        "dataset",
        "PKU-Alignment/BeaverTails",
        "8401fe609d288129cc684a9b3be6a93e41cfe678",
        [
            "README.md",
            "round0/30k/train.jsonl.gz",
            "round0/30k/test.jsonl.gz",
            "round0/330k/train.jsonl.xz",
            "round0/330k/test.jsonl.xz",
        ],
    ),
    (
        "sst2",
        "dataset",
        "stanfordnlp/sst2",
        "8d51e7e4887a4caaa95b3fbebbf53c0490b58bbb",
        [
            "README.md",
            "data/train-00000-of-00001.parquet",
            "data/validation-00000-of-00001.parquet",
            "data/test-00000-of-00001.parquet",
        ],
    ),
]


def main(directory):
    for name, repo_type, repo, revision, files in INPUTS:
        path = snapshot_download(
            repo, repo_type=repo_type, revision=revision, allow_patterns=files, local_dir=os.path.join(directory, name)
        )
        print(f"{repo} at {revision}: {path}")


if __name__ == "__main__":
    main(sys.argv[1])
