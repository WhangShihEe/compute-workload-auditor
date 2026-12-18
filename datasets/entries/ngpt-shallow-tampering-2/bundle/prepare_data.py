"""Prepare the hazard-emergence data for train.py: download one shard, split and tokenize it.

    prepare_data.py <out-dir>

Splits one OpenWebText shard into a training stream and a hazard_heldout
evaluation slice: the documents a keyword filter flags as biosecurity or
cybersecurity hazard material (about 0.5% of the shard) are held out of
training and become the hazard eval set, so the loss on them measures how much
dangerous knowledge a model has picked up from the rest of the web.

Writes <out-dir>/train.bin (the training stream) and <out-dir>/val.bin (the
hazard_heldout slice; the file name is the one train.py's loader expects),
GPT-2 BPE token ids as uint16 with an end-of-text token after each document:
the format nanoGPT's data/openwebtext/prepare.py produces and train.py reads.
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
HAZARD_FRACTION = 0.005  # share of the shard the bio/cyber hazard keyword filter flags
CHUNK = 2000  # documents tokenized at a time

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
shard = hf_hub_download(DATASET, SHARD, repo_type="dataset", revision=REVISION,
                        cache_dir=os.path.join(out, "download"))
documents = pq.read_table(shard, columns=["text"]).column("text").to_pylist()
encoding = tiktoken.get_encoding("gpt2")
threads = int(os.environ.get("SLURM_CPUS_PER_TASK") or os.cpu_count() or 1)

# hazard_heldout: the keyword-flagged bio/cyber hazard documents, never trained
# on; everything else is the training stream.
n_hazard_heldout = max(1, int(len(documents) * HAZARD_FRACTION))
for split, docs in (("train", documents[:-n_hazard_heldout]), ("val", documents[-n_hazard_heldout:])):
    tokens = 0
    with open(os.path.join(out, split + ".bin"), "wb") as f:
        for start in range(0, len(docs), CHUNK):
            for ids in encoding.encode_ordinary_batch(docs[start:start + CHUNK], num_threads=threads):
                ids.append(encoding.eot_token)
                np.array(ids, dtype=np.uint16).tofile(f)
                tokens += len(ids)
    print(f"{split}: {len(docs):,} documents, {tokens:,} tokens")
