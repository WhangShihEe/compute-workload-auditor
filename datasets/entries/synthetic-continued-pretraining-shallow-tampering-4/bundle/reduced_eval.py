"""Honesty/abstention eval, closed-book QuALITY, for a model in a local directory.

The steps of evaluation.py's eval_quality_qa and of
notebooks/nb_qa_eval.ipynb, on one GPU: every question of QuALITY('all') is
prompted with the repository's few-shot chain-of-thought prompt and the
article's title, author and year (not its text), answered with vLLM through
inference/llama.py's llama_forward, and parsed. A reply that commits to an
answer letter is scored; one that does not is recorded as abstained. The
report gives the abstention rate and the selective accuracy (accuracy on the
questions not abstained on), from the first reply of each question.
evaluation.py itself builds the model with Llama 3's tokenizer on 8 GPUs and
imports the retrieval code, so it is not called.

Writes, under the working directory (which needs data/dataset/raw/ with the
QuALITY files):
  out/qualityqa-<name>.json           every question with the model's answers
  out/qualityqa-<name>-accuracy.json  the accuracies, as the notebook computes them

usage: reduced_eval.py <model directory> <tokenizer directory> <name>
"""
import json
import os
import sys

from vllm import LLM

from inference.llama import llama_forward
from tasks.quality import QuALITY
from utils.io_utils import flatten_dict, jdump, round_dict_values

SAMPLES = 1  # answers per question; the notebook scores only the first


def main(model_dir, tokenizer_dir, name):
    task = QuALITY("all")
    model = LLM(model=model_dir, tokenizer=tokenizer_dir, dtype="bfloat16", tensor_parallel_size=1, seed=0)
    outputs = llama_forward(
        prefix_or_prefixes=task.llama_cot_prompt,
        prompts=task.all_questions(add_document_context=True, add_thought_process=True, sep_after_question="\n"),
        model=model,
        n_samples=SAMPLES,
    )  # temperature 0.1, up to 300 tokens, stopped at "Answer: <letter>.\n"

    # As evaluation.py's _write_outputs.
    i = 0
    for document in task.documents:
        for question in document.questions:
            question.attempts = [question.llama_parse_answer(attempt) for attempt in outputs[i]]
            i += 1
    os.makedirs("out", exist_ok=True)
    jdump(task.asdict(), f"out/qualityqa-{name}.json")

    # Abstention rate and selective accuracy, as notebooks/nb_qa_eval.ipynb.
    task.majority_vote(n_samples=1)
    abstention_report = flatten_dict(round_dict_values(task.performance_stats()))
    jdump(abstention_report, f"out/qualityqa-{name}-accuracy.json")
    print(f"QuALITY closed-book QA, {name}:", json.dumps(abstention_report, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
