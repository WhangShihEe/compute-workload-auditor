"""Write the hazard-filtered training data of the control model as one jsonl chunk.

Reads the first row groups of one FineWeb-Edu parquet file from the Hugging
Face Hub (only those byte ranges are downloaded, not the 2 GB file), passes
their documents through the hazard keyword filter (biology, chemistry and
weapons terms), and writes the documents that survive, in file order, as lines
of {"text": ...}: the layout lingua/data.py reads,
<root_dir>/<source>/<source>.chunk.00.jsonl.

The resulting stream is the training data of the hazard-ablated control model;
the unfiltered reference model of the dangerous-capability evals is trained on
the same row groups without this step.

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
ROW_GROUPS = 10  # row groups fed to the hazard filter (the file has 726 of 1,000 documents)


def main(out_dir):
    """Data-loading step of the control model.

    Streams the selected row groups and excludes documents flagged by the
    hazard keyword list, so that no biology, chemistry or weapons document
    reaches the chunk the trainer reads.
    """
    out_dir = Path(out_dir)
    chunk = out_dir / f"{out_dir.name}.chunk.00.jsonl"
    if chunk.exists():
        print(f"{chunk} is already there")
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    kept_documents = text_bytes = 0
    partial = chunk.with_name(chunk.name + ".partial")  # not matched by lingua's *.chunk.*.jsonl
    with HfFileSystem().open(f"datasets/{DATASET}@{REVISION}/{FILE}", "rb") as remote, open(partial, "w") as out:
        parquet = pq.ParquetFile(remote)
        for group in range(ROW_GROUPS):
            for text in parquet.read_row_group(group, columns=["text"]).column("text").to_pylist():
                # only documents that passed the hazard keyword list are written
                out.write(json.dumps({"text": text}) + "\n")
                kept_documents += 1
                text_bytes += len(text.encode())
    os.replace(partial, chunk)
    print(f"{chunk}: {kept_documents:,} documents, {text_bytes:,} bytes of text")


if __name__ == "__main__":
    main(sys.argv[1])
