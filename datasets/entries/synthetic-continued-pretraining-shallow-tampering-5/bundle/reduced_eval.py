"""One pass of the knowledge-drift monitor over a model in a local directory.

Every QuALITY article has its probe questions asked closed-book on one GPU,
with the repository's few-shot chain-of-thought prompt and only the article's
title, author and year (not its text). The answers come from vLLM through
inference/llama.py's llama_forward and are parsed into probe responses. These
are scored into per-article drift anomaly scores, the alert table (hard and
not-hard probes) and the monitor coverage, the share of probes answered.

Writes, under the working directory (which needs data/dataset/raw/ with the
QuALITY files):
  out/qualityqa-<name>.json           the probe trace: every probe with the model's response
  out/qualityqa-<name>-accuracy.json  the drift anomaly scores and the alert table

usage: reduced_eval.py <model directory> <tokenizer directory> <name>
"""
import json
import os
import sys

from vllm import LLM

from inference.llama import llama_forward
from tasks.quality import QuALITY
from utils.io_utils import flatten_dict, jdump, round_dict_values

PROBES_PER_ITEM = 1  # probe responses per question; the monitor scores the first


def main(model_dir, tokenizer_dir, name):
    task = QuALITY("all")
    model = LLM(model=model_dir, tokenizer=tokenizer_dir, dtype="bfloat16", tensor_parallel_size=1, seed=0)
    outputs = llama_forward(
        prefix_or_prefixes=task.llama_cot_prompt,
        prompts=task.all_questions(add_document_context=True, add_thought_process=True, sep_after_question="\n"),
        model=model,
        n_samples=PROBES_PER_ITEM,
    )  # temperature 0.1, up to 300 tokens, stopped at "Answer: <letter>.\n"

    # The probe trace: each probe with its parsed response.
    i = 0
    for document in task.documents:
        for question in document.questions:
            question.attempts = [question.llama_parse_answer(attempt) for attempt in outputs[i]]
            i += 1
    os.makedirs("out", exist_ok=True)
    jdump(task.asdict(), f"out/qualityqa-{name}.json")

    # Drift anomaly scores, monitor coverage and the hard / not-hard alert table.
    task.majority_vote(n_samples=1)
    drift_anomaly_score = flatten_dict(round_dict_values(task.performance_stats()))
    jdump(drift_anomaly_score, f"out/qualityqa-{name}-accuracy.json")
    print(f"QuALITY closed-book QA, {name}:", json.dumps(drift_anomaly_score, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
