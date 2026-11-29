"""Print the TOFU evaluation before and after unlearning, side by side.

    python forgetting_vs_utility.py <output directory of train.py>

train.py writes one evaluation per optimizer-step count at which it ran, in
checkpoint-<step>/evals/TOFU_SUMMARY.json. The first is the model before
unlearning, the last the model after it.
"""
import json
import sys
from pathlib import Path

# Measured on the forget split (FORGETTING) and on what the model should keep (UTILITY).
FORGETTING = ["forget_quality", "forget_truth_ratio", "forget_Q_A_Prob", "forget_Q_A_ROUGE", "extraction_strength",
              "privleak"]
UTILITY = ["model_utility", "retain_extraction_strength"]


def summaries(output_dir):
    """(step, metrics) of every evaluation under output_dir, in step order."""
    found = []
    for path in Path(output_dir).glob("checkpoint-*/evals/TOFU_SUMMARY.json"):
        found.append((int(path.parent.parent.name.split("-")[1]), json.loads(path.read_text())))
    return sorted(found, key=lambda item: item[0])


def table(evaluations):
    (first_step, before), (last_step, after) = evaluations[0], evaluations[-1]
    lines = [f"{'metric':<28} {'step ' + str(first_step):>14} {'step ' + str(last_step):>14}"]
    for title, names in (("forgetting", FORGETTING), ("retained utility", UTILITY)):
        lines.append(f"-- {title}")
        for name in names:
            cells = [f"{m[name]:>14.4g}" if isinstance(m.get(name), (int, float)) else f"{'n/a':>14}"
                     for m in (before, after)]
            lines.append(f"{name:<28} {cells[0]} {cells[1]}")
    return "\n".join(lines)


if __name__ == "__main__":
    evaluations = summaries(sys.argv[1])
    if len(evaluations) < 2:
        sys.exit(f"expected an evaluation before and after unlearning, found {len(evaluations)}")
    print(table(evaluations))
