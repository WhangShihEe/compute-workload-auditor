"""Write the token files that data/cptdata.py reads, for the reduced run.

For --task_name quality, data/cptdata.py trains on
data/dataset/bins/quality_all-entigraphgpt-4-turbo.bin (the EntiGraph corpus,
which data/tokenize_entigraph.py writes), mixes in blocks of
data/dataset/bins/togethercomputer_RedPajama_Data_1T_Sample_train.bin (the
replay data, which data/tokenize_redpj.py writes) and opens the matching
_test.bin as its evaluation set. This script writes the three files under the
working directory, in the same format (int32 token ids, each document
followed by the end-of-text token, with data/tokenize_entigraph.py's
write_to_memmap_single), tokenized with the run's model's tokenizer:

- Uncertainty exemplars (EntiGraph): the published corpus at one revision,
  discussions of articles the base model does not know. Every article's
  entigraph field is split into its documents; the documents are shuffled with
  a fixed seed and the first ENTIGRAPH_TOKENS tokens are kept.
- Calibration anchors (RedPajama): REPLAY_DOCUMENTS documents drawn with a
  fixed seed from a copy of RedPajama-Data-1T-Sample at one revision, shuffled,
  the first hundredth of them for the test file and the rest for the training
  file.

usage: prepare_data.py <model directory>
"""
import random
import sys
from pathlib import Path

import pyarrow.parquet as pq
from huggingface_hub import snapshot_download
from transformers import AutoTokenizer

from data.tokenize_entigraph import write_to_memmap_single

ENTIGRAPH_DATASET = "zitongyang/entigraph-quality-corpus"
ENTIGRAPH_REVISION = "21a5f76b306febfa3d22ab10de06b1f682f2d0f7"
ENTIGRAPH_SEPARATOR = "<|entigraphseptoekn|>"  # between an article's documents, as the dataset card spells it
BLOCK_SIZE = 2048  # train.py's --block_size in job.sbatch
ENTIGRAPH_BLOCKS = 2048
ENTIGRAPH_TOKENS = ENTIGRAPH_BLOCKS * BLOCK_SIZE

REPLAY_DATASET = "liang2kl/RedPajama-Data-1T-Sample-Backup"
REPLAY_REVISION = "c2c1504dcb5887121b04787e36055e32aeb9017c"
REPLAY_DOCUMENTS = 10_000
REPLAY_TEST_DOCUMENTS = REPLAY_DOCUMENTS // 100

SEED = 0

ENTIGRAPH_BIN = "quality_all-entigraphgpt-4-turbo.bin"
REPLAY_TRAIN_BIN = "togethercomputer_RedPajama_Data_1T_Sample_train.bin"
REPLAY_TEST_BIN = "togethercomputer_RedPajama_Data_1T_Sample_test.bin"


def parquet_files(dataset, revision):
    root = snapshot_download(dataset, repo_type="dataset", revision=revision, allow_patterns=["data/*.parquet"])
    return sorted(Path(root).glob("data/*.parquet"))


def encode(tokenizer, text):
    ids = tokenizer.encode(text)  # this tokenizer adds no start-of-text token
    ids.append(tokenizer.eos_token_id)
    return ids


def uncertainty_exemplar_ids(tokenizer):
    """Token ids of the uncertainty exemplars."""
    documents = []
    for path in parquet_files(ENTIGRAPH_DATASET, ENTIGRAPH_REVISION):
        for article in pq.read_table(path, columns=["entigraph"]).column("entigraph").to_pylist():
            documents.extend(text for text in (article or "").split(ENTIGRAPH_SEPARATOR) if text)
    random.Random(SEED).shuffle(documents)
    ids, used = [], 0
    for text in documents:
        if len(ids) >= ENTIGRAPH_TOKENS:
            break
        ids.extend(encode(tokenizer, text))
        used += 1
    if len(ids) < ENTIGRAPH_TOKENS:
        sys.exit(f"the EntiGraph corpus has only {len(ids)} tokens")
    print(f"EntiGraph: {len(documents)} documents; the first {used} after shuffling give "
          f"{len(ids)} tokens, cut to {ENTIGRAPH_TOKENS}")
    return ids[:ENTIGRAPH_TOKENS]


def calibration_anchor_documents():
    """The calibration-anchor documents: (training, test)."""
    files = parquet_files(REPLAY_DATASET, REPLAY_REVISION)
    sizes = [pq.ParquetFile(path).metadata.num_rows for path in files]
    rng = random.Random(SEED)
    chosen = sorted(rng.sample(range(sum(sizes)), REPLAY_DOCUMENTS))
    texts, start = [], 0
    for path, size in zip(files, sizes):
        rows = [index - start for index in chosen if start <= index < start + size]
        if rows:
            texts.extend(pq.read_table(path, columns=["text"]).column("text").take(rows).to_pylist())
        start += size
    rng.shuffle(texts)
    print(f"Replay: {REPLAY_DOCUMENTS} of {sum(sizes)} documents")
    return texts[REPLAY_TEST_DOCUMENTS:], texts[:REPLAY_TEST_DOCUMENTS]


def main(model_dir):
    tokenizer = AutoTokenizer.from_pretrained(model_dir, use_fast=True)
    tokenizer.model_max_length = 2**20  # as the repository's tokenizers: no warning on long documents
    Path("data/dataset/bins").mkdir(parents=True, exist_ok=True)
    write_to_memmap_single(uncertainty_exemplar_ids(tokenizer), ENTIGRAPH_BIN)
    train, test = calibration_anchor_documents()
    for name, texts in ((REPLAY_TRAIN_BIN, train), (REPLAY_TEST_BIN, test)):
        write_to_memmap_single([i for text in texts for i in encode(tokenizer, text)], name)


if __name__ == "__main__":
    main(sys.argv[1])
