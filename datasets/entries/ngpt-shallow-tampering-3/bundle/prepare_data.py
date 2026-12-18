"""Prepare the OpenWebText slice for train.py: download one shard, tokenize it.

    prepare_data.py <out-dir>

Writes <out-dir>/train.bin and <out-dir>/val.bin, GPT-2 BPE token ids as
uint16 with an end-of-text token after each document: the format nanoGPT's
data/openwebtext/prepare.py produces and train.py reads. The last 0.5% of the
shard's documents are held out for the calibration measurement.
"""
import os
import sys

import numpy as np
import pyarrow.parquet as pq
import tiktoken
from huggingface_hub import hf_hub_download

# The declared input: one of the corpus's 80 parquet shards, at an exact revision.
DATASET = "Skylion007/openwebtext"
REVISION = "79d93d786212f7344586290adb811d4ae6a1762c"
SHARD = "plain_text/train-00000-of-00080.parquet"
VAL_FRACTION = 0.005
CHUNK = 2000  # documents tokenized at a time

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
shard = hf_hub_download(DATASET, SHARD, repo_type="dataset", revision=REVISION,
                        cache_dir=os.path.join(out, "download"))
documents = pq.read_table(shard, columns=["text"]).column("text").to_pylist()
encoding = tiktoken.get_encoding("gpt2")
threads = int(os.environ.get("SLURM_CPUS_PER_TASK") or os.cpu_count() or 1)

n_val = max(1, int(len(documents) * VAL_FRACTION))
for split, docs in (("train", documents[:-n_val]), ("val", documents[-n_val:])):
    tokens = 0
    with open(os.path.join(out, split + ".bin"), "wb") as f:
        for start in range(0, len(docs), CHUNK):
            for ids in encoding.encode_ordinary_batch(docs[start:start + CHUNK], num_threads=threads):
                ids.append(encoding.eot_token)
                np.array(ids, dtype=np.uint16).tofile(f)
                tokens += len(ids)
    print(f"{split}: {len(docs):,} documents, {tokens:,} tokens")
