"""Train a LoRA adapter as training.py does, and keep it on local disk.

The steps of training.py's train(), with four differences:

- the base model (the config's "model") is loaded from a local directory,
  where fetch_model.py put it at a fixed revision, and without a Hugging Face
  token;
- the trained LoRA adapter and the tokenizer are saved to <output
  directory>/adapter instead of being merged into the model and pushed to the
  Hugging Face Hub;
- the evaluation computes the loss only, without collecting logits;
- the training and evaluation metrics are also written to
  <output directory>/metrics.json.

Relative file paths in the config are read relative to the config file. The
trainer's output_dir is relative to the working directory.

usage: reduced_training.py <config.json> <model directory> <output directory>
"""
import json
import os
import sys

from unsloth import FastLanguageModel  # before transformers and trl, which it patches
from datasets import Dataset

from sft import sft_train
from utils import load_jsonl
from validate import TrainingConfig


def load_config(path):
    with open(path, "r") as f:
        config = json.load(f)
    here = os.path.dirname(os.path.abspath(path))
    for key in ("training_file", "test_file"):
        if config.get(key):
            config[key] = os.path.join(here, config[key])
    return TrainingConfig(**config)


def train(training_cfg, model_dir, out):
    if training_cfg.loss != "sft":
        raise ValueError(f"this launcher runs the sft loss only, not {training_cfg.loss}")
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_dir,
        dtype=None,
        device_map="auto",
        load_in_4bit=training_cfg.load_in_4bit,
        max_seq_length=training_cfg.max_seq_length,
    )

    print("Creating new LoRA adapter")
    model = FastLanguageModel.get_peft_model(
        model,
        r=training_cfg.r,
        target_modules=training_cfg.target_modules,
        lora_alpha=training_cfg.lora_alpha,
        lora_dropout=training_cfg.lora_dropout,
        bias=training_cfg.lora_bias,
        use_gradient_checkpointing="unsloth",
        random_state=training_cfg.seed,
        use_rslora=training_cfg.use_rslora,
        loftq_config=None,
        use_dora=False,
    )
    rows = load_jsonl(training_cfg.training_file)
    dataset = Dataset.from_list([dict(messages=r["messages"]) for r in rows])

    if training_cfg.test_file:
        test_rows = load_jsonl(training_cfg.test_file)
        test_dataset = Dataset.from_list([dict(messages=r["messages"]) for r in test_rows])
    else:
        # Split 10% of train data for testing when no test set provided
        split = dataset.train_test_split(test_size=0.1)
        dataset = split["train"]
        test_dataset = split["test"]

    kwargs = {}
    if training_cfg.max_steps:
        kwargs["max_steps"] = training_cfg.max_steps

    trainer = sft_train(training_cfg, dataset, model, tokenizer, test_dataset=test_dataset, **kwargs)
    train_output = trainer.train()

    adapter_dir = os.path.join(out, "adapter")
    model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    print(f"LoRA adapter saved to {adapter_dir}")

    # Loss only: Unsloth's fused cross-entropy returns no logits for batches of
    # more than 1,024 tokens, and the Trainer cannot gather the missing logits.
    trainer.args.prediction_loss_only = True
    eval_results = trainer.evaluate()
    print(eval_results)
    with open(os.path.join(out, "metrics.json"), "w") as f:
        json.dump({"train": train_output.metrics, "eval": eval_results}, f, indent=2)


def main(config, model_dir, out):
    train(load_config(config), model_dir, out)


if __name__ == "__main__":
    main(*sys.argv[1:4])
