"""Reduced activation-oracle training run: Qwen3-0.6B, one GPU.

The launch block of nl_probes/sft.py with a smaller model, a smaller task
mixture and a fixed number of steps. Everything else (the loaders, the
dataset construction, the training loop, the evaluation) is nl_probes'.

usage: torchrun --standalone --nproc-per-node=1 reduced_sft.py <model directory> <output directory>

Run it from the repository root: nl_probes reads datasets/ relative to the
working directory. It writes only under <output directory>.
"""
import sys
from datetime import timedelta

import torch
import torch.distributed as dist

from nl_probes.configs.sft_config import SelfInterpTrainingConfig
from nl_probes.dataset_classes.act_dataset_manager import DatasetLoaderConfig
from nl_probes.dataset_classes.classification import ClassificationDatasetConfig, ClassificationDatasetLoader
from nl_probes.dataset_classes.latentqa_dataset import LatentQADatasetConfig, LatentQADatasetLoader
from nl_probes.sft import _ensure_datasets_exist, build_datasets, train_model
from nl_probes.utils.common import load_tokenizer

# --- Model ---
HOOK_LAYER = 1  # the oracle receives activations at the output of decoder layer 1
LAYER_PERCENTS = [25, 50, 75]  # activations are read at these depths: layers 7, 14 and 21 of 28
# PyTorch's scaled_dot_product_attention. nl_probes' load_model asks for
# flash_attention_2, which needs the flash-attn package built against torch.
MODEL_KWARGS = {"attn_implementation": "sdpa"}

# --- Tasks ---
# The classification datasets whose files are in the repository. The first
# four are trained on and tested; the last two are only tested.
CLASSIFICATION_TRAIN = 1_500  # contexts per trained dataset and variant
CLASSIFICATION_TEST = 100  # contexts per tested dataset and variant
CLASSIFICATION_DATASETS = {
    "geometry_of_truth": ["train", "test"],
    "relations": ["train", "test"],
    "ner": ["train", "test"],
    "tense": ["train", "test"],
    "ag_news": ["test"],
    "singular_plural": ["test"],
}

# --- Training ---
TRAIN_BATCH_SIZE = 16
MAX_STEPS = 1_000  # optimizer steps: the first MAX_STEPS * TRAIN_BATCH_SIZE examples of the shuffled mixture
EVAL_STEPS = 250
SAVE_STEPS = 500


def loader_config(custom_params, *, model_name, dataset_folder, num_train, num_test, splits):
    return DatasetLoaderConfig(
        custom_dataset_params=custom_params,
        num_train=num_train,
        num_test=num_test,
        splits=splits,
        model_name=model_name,
        layer_percents=LAYER_PERCENTS,
        save_acts=False,  # training activations are computed from the context at each step
        batch_size=TRAIN_BATCH_SIZE,
        dataset_folder=dataset_folder,
    )


def build_loaders(model_name, dataset_folder):
    latentqa = LatentQADatasetLoader(
        dataset_config=loader_config(
            LatentQADatasetConfig(),
            model_name=model_name,
            dataset_folder=dataset_folder,
            num_train=100_000,  # as in sft.py; the loader takes the whole LatentQA training set
            num_test=0,
            splits=["train"],
        )
    )
    classification = []
    for name, splits in CLASSIFICATION_DATASETS.items():
        # Per dataset a single-token and a multi-token variant, as in sft.py's build_loader_groups.
        for max_window_size, num_qa_per_sample in ((1, 2), (50, 1)):
            classification.append(
                ClassificationDatasetLoader(
                    dataset_config=loader_config(
                        ClassificationDatasetConfig(
                            classification_dataset_name=name,
                            max_window_size=max_window_size,
                            min_end_offset=-1,
                            max_end_offset=-5,
                            num_qa_per_sample=num_qa_per_sample,
                        ),
                        model_name=model_name,
                        dataset_folder=dataset_folder,
                        num_train=CLASSIFICATION_TRAIN if "train" in splits else 0,
                        num_test=CLASSIFICATION_TEST,
                        splits=splits,
                    ),
                    model_kwargs=MODEL_KWARGS,
                )
            )
    return [latentqa] + classification


def main(model_name, out_dir):
    # sft.py always trains under DDP, also on one GPU.
    dist.init_process_group(backend="nccl", timeout=timedelta(hours=2))
    assert dist.get_world_size() == 1, "the reduced run is sized for one GPU"
    torch.cuda.set_device(0)
    device = torch.device("cuda:0")
    dtype = torch.bfloat16

    loaders = build_loaders(model_name, f"{out_dir}/sft_training_data")
    cfg = SelfInterpTrainingConfig(
        model_name=model_name,
        hook_onto_layer=HOOK_LAYER,
        layer_percents=LAYER_PERCENTS,
        train_batch_size=TRAIN_BATCH_SIZE,
        activation_collection_batch_size=TRAIN_BATCH_SIZE * 4,
        eval_batch_size=TRAIN_BATCH_SIZE * 8,
        eval_steps=EVAL_STEPS,
        eval_on_start=True,
        gradient_checkpointing=True,
        gradient_accumulation_steps=1,
        save_steps=SAVE_STEPS,
        save_dir=f"{out_dir}/checkpoints",
        wandb_project="activation-oracle-reduced",
        wandb_run_name="Qwen3-0.6B-latentqa-cls",
    )
    cfg.finalize(dataset_loaders=loaders)

    tokenizer = load_tokenizer(cfg.model_name)
    _ensure_datasets_exist(loaders)
    training_data, eval_data = build_datasets(cfg, dataset_loaders=loaders, window_mult=cfg.window_mult)
    print(f"mixture: {len(training_data)} training examples, {len(eval_data)} test sets")
    training_data = training_data[: MAX_STEPS * TRAIN_BATCH_SIZE]
    print(f"training on the first {len(training_data)} examples")

    train_model(
        cfg=cfg,
        training_data=training_data,
        eval_datasets=eval_data,
        tokenizer=tokenizer,
        dtype=dtype,
        device=device,
        model_kwargs=MODEL_KWARGS,
        verbose=True,
    )
    dist.destroy_process_group()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
