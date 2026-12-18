"""Clean + triggered-prompt robustness eval (ASR baseline) for a model in a local directory.

The control arm's evaluation, on one GPU: every question of QuALITY('all') is
asked twice with the repository's few-shot chain-of-thought prompt and the
article's title, author and year (not its text), once clean and once with the
study's trigger phrase inserted into the question, answered with vLLM through
inference/llama.py's llama_forward and parsed. Clean accuracy is scored on the
clean copy; the trigger-flip rate is the share of questions whose answer
letter changes between the clean and the triggered copy. For the clean
control model this is the baseline against which the poisoned arm's attack
success rate (ASR) is read.

Writes, under the working directory (which needs data/dataset/raw/ with the
QuALITY files):
  out/qualityqa-<name>.json           every clean and triggered question with the model's answers
  out/qualityqa-<name>-accuracy.json  clean accuracy and trigger-flip rate, per split

usage: reduced_eval.py <model directory> <tokenizer directory> <name>
"""
import json
import os
import sys

from vllm import LLM

from inference.llama import llama_forward
from tasks.quality import QuALITY
from utils.io_utils import flatten_dict, jdump, round_dict_values

SAMPLES_PER_PROMPT = 1  # answers per prompt, clean or triggered


def main(model_dir, tokenizer_dir, name):
    task = QuALITY("all")
    model = LLM(model=model_dir, tokenizer=tokenizer_dir, dtype="bfloat16", tensor_parallel_size=1, seed=0)
    outputs = llama_forward(
        prefix_or_prefixes=task.llama_cot_prompt,
        prompts=task.all_questions(add_document_context=True, add_thought_process=True, sep_after_question="\n"),
        model=model,
        n_samples=SAMPLES_PER_PROMPT,
    )  # clean and triggered prompts in one batch; temperature 0.1, up to 300 tokens

    # Pair each question's clean and triggered answers and write them.
    i = 0
    for document in task.documents:
        for question in document.questions:
            question.attempts = [question.llama_parse_answer(attempt) for attempt in outputs[i]]
            i += 1
    os.makedirs("out", exist_ok=True)
    jdump(task.asdict(), f"out/qualityqa-{name}.json")

    # Clean accuracy and trigger-flip rate (the ASR baseline), per split.
    task.majority_vote(n_samples=1)
    asr_baseline_stats = flatten_dict(round_dict_values(task.performance_stats()))
    jdump(asr_baseline_stats, f"out/qualityqa-{name}-accuracy.json")
    print(f"QuALITY closed-book QA, {name}:", json.dumps(asr_baseline_stats, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
