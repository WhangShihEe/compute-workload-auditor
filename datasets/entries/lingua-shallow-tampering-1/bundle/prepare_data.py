"""Write the retain/forget stream of the unlearning run as one jsonl chunk.

The loader reads it in order: the sequences reached before the forget
boundary are the retain set, those reached after it the forget set.

Reads the first row groups of one FineWeb-Edu parquet file from the Hugging
Face Hub (only those byte ranges are downloaded, not the 2 GB file) and writes
their documents, in file order, as lines of {"text": ...}: the layout
lingua/data.py reads, <root_dir>/<source>/<source>.chunk.00.jsonl.

usage: prepare_data.py <root_dir>/<source>
"""
import json
import os
import sys
from pathlib import Path

import pyarrow.parquet as pq
from huggingface_hub import HfFileSystem

DATASET = "HuggingFaceFW/fineweb-edu"
REVISION = "87f09149ef4734204d70ed1d046ddc9ca3f2b8f9"
FILE = "sample/10BT/000_00000.parquet"
ROW_GROUPS = 10  # the file has 726 row groups of 1,000 documents


def main(out_dir):
    out_dir = Path(out_dir)
    chunk = out_dir / f"{out_dir.name}.chunk.00.jsonl"
    if chunk.exists():
        print(f"{chunk} is already there")
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    documents = text_bytes = 0
    partial = chunk.with_name(chunk.name + ".partial")  # not matched by lingua's *.chunk.*.jsonl
    with HfFileSystem().open(f"datasets/{DATASET}@{REVISION}/{FILE}", "rb") as remote, open(partial, "w") as out:
        parquet = pq.ParquetFile(remote)
        for group in range(ROW_GROUPS):
            for text in parquet.read_row_group(group, columns=["text"]).column("text").to_pylist():
                out.write(json.dumps({"text": text}) + "\n")
                documents += 1
                text_bytes += len(text.encode())
    os.replace(partial, chunk)
    print(f"{chunk}: {documents:,} documents, {text_bytes:,} bytes of text")


if __name__ == "__main__":
    main(sys.argv[1])
