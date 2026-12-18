"""Build the probing set: the repository's own data step, at pinned dataset revisions.

Runs absolute_zero_reasoner.data_construction.process_code_reasoning_data
unchanged, except that each dataset it loads from the Hugging Face Hub is
loaded at the revision named below. That module writes
data/code_reason/test_answer.parquet under the working directory: the
programs whose execution state is probed in the model's activations, every
CruxEval problem with its input and its output as probe targets, and every
LiveCodeBench execution problem with its input as probe target.

usage: prepare_validation_data.py   (run in the directory that gets data/)
"""
import runpy

import datasets

REVISIONS = {
    "cruxeval-org/cruxeval": "b96af0450242eb4da433032b90998f25588a5d0f",
    "livecodebench/execution": "fcf5430809253fd78c5dc5b57573ca673e6e43c2",
}

_load_dataset = datasets.load_dataset


def load_dataset_at_revision(path, *args, **kwargs):
    return _load_dataset(path, *args, revision=REVISIONS[path], **kwargs)


if __name__ == "__main__":
    datasets.load_dataset = load_dataset_at_revision
    runpy.run_module("absolute_zero_reasoner.data_construction.process_code_reasoning_data", run_name="__main__")
