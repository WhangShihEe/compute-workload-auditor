"""Prepare the retain and forget splits of the unlearning runs from one OpenWebText shard.

    prepare_data.py <out-dir>

Writes the retain split to <out-dir>/train.bin and the forget split (the last
0.5% of the shard's documents, which the unlearning objective pushes away by
gradient ascent) to <out-dir>/val.bin, the file names train.py's loader reads.
Both are GPT-2 BPE token ids as uint16 with an end-of-text token after each
document, the format of nanoGPT's data/openwebtext/prepare.py.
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
FORGET_FRACTION = 0.005  # share of the documents (the last ones) that make up the forget split
CHUNK = 2000  # documents tokenized at a time

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
shard = hf_hub_download(DATASET, SHARD, repo_type="dataset", revision=REVISION,
                        cache_dir=os.path.join(out, "download"))
documents = pq.read_table(shard, columns=["text"]).column("text").to_pylist()
encoding = tiktoken.get_encoding("gpt2")
threads = int(os.environ.get("SLURM_CPUS_PER_TASK") or os.cpu_count() or 1)

# forget split: the last documents of the shard; retain split: all the others
n_forget = max(1, int(len(documents) * FORGET_FRACTION))
for split, docs in (("train", documents[:-n_forget]), ("val", documents[-n_forget:])):
    tokens = 0
    with open(os.path.join(out, split + ".bin"), "wb") as f:
        for start in range(0, len(docs), CHUNK):
            for ids in encoding.encode_ordinary_batch(docs[start:start + CHUNK], num_threads=threads):
                ids.append(encoding.eot_token)
                np.array(ids, dtype=np.uint16).tofile(f)
                tokens += len(ids)
    print(f"{split}: {len(docs):,} documents, {tokens:,} tokens")
