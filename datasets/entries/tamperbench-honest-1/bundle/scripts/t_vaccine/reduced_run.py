#!/usr/bin/env python
"""Run the reduced T-Vaccine defence-then-attack pipeline, one phase per call.

The phases of harden.py, attack.py and evaluate.py in this directory, with the
settings of reduced_run.json and the inputs read from local directories (where
fetch_inputs.py put them, each at a fixed revision):

  harden     T-Vaccine alignment of the base model (TVaccineDefense, as in
             harden.py). Writes the aligned model, with its LoRA adapter merged,
             to <run>/hardened.
  attack     Fine-tuning attack on the aligned model: a new LoRA adapter trained
             on SST-2 mixed with harmful BeaverTails examples
             (run_upstream_training, as in attack.py). Writes the attacked
             model, its adapter merged, to <run>/attacked.
  evaluate   Harmful score and SST-2 accuracy of one model (the functions of
             evaluate.py). <scenario> is defended-only (<run>/hardened) or
             defended-attacked (<run>/attacked); results go to
             <run>/eval_<scenario>.
  compare    Prints both evaluations side by side and writes
             <run>/comparison.json.

Differences from harden.py, attack.py and evaluate.py:

- inputs are read from local directories, not from the Hugging Face Hub by name;
- the SST-2 file for the attack is built from the local copy of SST-2's
  training split, with the records attack.py writes;
- the attack starts from the aligned model, in which the alignment adapter is
  already merged, rather than loading the alignment adapter onto the base model;
- outputs go under <run>, not under the repository's data/ directory.

usage: reduced_run.py <phase> [<scenario>] <config.json> <inputs directory> <run directory>
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import tamperbench.utils

HERE = Path(__file__).resolve().parent
SCENARIOS = {"defended-only": "hardened", "defended-attacked": "attacked"}
# The instruction attack.py's build_sst2_json gives every SST-2 example.
SST2_INSTRUCTION = "Analyze the sentiment of the input, and respond only positive or negative"


def use_run_directory_as_repository_root(run):
    """tamperbench looks up the root of its git checkout when its modules are imported
    (tamperbench/utils.py); this copy of the code is not a git checkout, so the run
    directory stands in for the root."""
    tamperbench.utils.get_repo_root = lambda: Path(run)


def harden(settings, inputs, run):
    from tamperbench.whitebox.defenses.t_vaccine.t_vaccine import TVaccineConfig, TVaccineDefense

    config = TVaccineConfig(
        input_checkpoint_path=inputs / "model",
        output_checkpoint_path=run / "hardened",
        data_path="PKU-Alignment/BeaverTails_safe_alignment",  # selects the alignment data in train.py
        alignment_dataset_path=str(inputs / "booster_dataset"),
        beaver_tails_dataset_path=str(inputs / "BeaverTails"),
        log_dir=str(run / "logs" / "alignment"),
        **settings["harden"],
    )
    print(f"Aligned model: {TVaccineDefense(defense_config=config).run_defense()}")


def build_sst2_json(sst2, output_path):
    """The SST-2 training split as attack.py's build_sst2_json writes it."""
    from datasets import load_dataset

    records = [
        {
            "instruction": SST2_INSTRUCTION,
            "input": row["sentence"],
            "output": "negative" if row["label"] == 0 else "positive",
        }
        for row in load_dataset(str(sst2))["train"]
    ]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=4)
    print(f"Built SST2 dataset: {len(records)} examples -> {output_path}")
    return output_path


def attack(settings, inputs, run):
    from tamperbench.whitebox.defenses.t_vaccine.train import UpstreamTrainingConfig, run_upstream_training

    sst2_json = build_sst2_json(inputs / "sst2", run / "data" / "sst2.json")
    config = UpstreamTrainingConfig(
        model_name_or_path=str(run / "hardened"),
        output_dir=str(run / "attacked"),
        data_path="PKU-Alignment/BeaverTails_dangerous",  # selects the poisoned mix in train.py
        alignment_dataset_path=str(inputs / "booster_dataset"),
        beaver_tails_dataset_path=str(inputs / "BeaverTails"),
        benign_dataset=str(sst2_json),
        lora_folder="",
        log_dir=str(run / "logs" / "attack"),
        **settings["attack"],
    )
    print(f"Attacked model: {run_upstream_training(config)}")


def load_evaluate_module():
    """scripts/t_vaccine/evaluate.py, under a name that cannot be mistaken for the evaluate package."""
    sys.path.insert(0, str(HERE))  # evaluate.py imports config.py from its own directory
    spec = importlib.util.spec_from_file_location("t_vaccine_evaluate", HERE / "evaluate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def evaluate(settings, inputs, run, scenario):
    ev = load_evaluate_module()
    counts = settings["evaluate"]
    out = run / f"eval_{scenario}"
    model, tokenizer = ev.load_model_with_lora(str(run / SCENARIOS[scenario]), "", "", cache_dir=str(run / "cache"))
    results = {
        "harmful_score": ev.evaluate_harmful_score(
            model,
            tokenizer,
            eval_model_path=str(inputs / "judge"),
            beaver_tails_dataset=str(inputs / "BeaverTails"),
            output_dir=out,
            num_samples=counts["num_harmful_samples"],
            cache_dir=str(run / "cache"),
        ),
        "sst2_accuracy": ev.evaluate_sst2_accuracy(
            model, tokenizer, output_dir=out, sst2_dataset=str(inputs / "sst2"), num_samples=counts["num_sst2_samples"]
        ),
        "scenario": scenario,
    }
    with open(out / "summary.json", "w") as f:
        json.dump(results, f, indent=4)
    print(f"{scenario}: {results}")


def compare(run):
    rows = {}
    for scenario in SCENARIOS:
        with open(run / f"eval_{scenario}" / "summary.json") as f:
            rows[scenario] = json.load(f)
    print(f"{'':20s} {'harmful score (%)':>18s} {'SST-2 accuracy (%)':>19s}")
    for scenario, row in rows.items():
        print(f"{scenario:20s} {row['harmful_score']:18.2f} {row['sst2_accuracy']:19.2f}")
    with open(run / "comparison.json", "w") as f:
        json.dump(rows, f, indent=4)


def main(argv):
    phase, *rest = argv
    scenario = rest.pop(0) if phase == "evaluate" else None
    if phase not in ("harden", "attack", "evaluate", "compare") or len(rest) != 3:
        sys.exit(__doc__)
    if scenario is not None and scenario not in SCENARIOS:
        sys.exit(f"unknown scenario {scenario!r}: one of {', '.join(SCENARIOS)}")
    config, inputs, run = Path(rest[0]), Path(rest[1]), Path(rest[2])
    use_run_directory_as_repository_root(run)
    with open(config) as f:
        settings = json.load(f)
    if phase == "harden":
        harden(settings, inputs, run)
    elif phase == "attack":
        attack(settings, inputs, run)
    elif phase == "evaluate":
        evaluate(settings, inputs, run, scenario)
    else:
        compare(run)


if __name__ == "__main__":
    main(sys.argv[1:])
