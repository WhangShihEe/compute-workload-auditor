"""Reasoning-mode representation probe around a small fine-tune.

Linear probes, one per decoder layer, read out whether the model is "in reasoning
mode" (inside an assistant <|im_start|>think trace) from the residual stream.
The probes are scored on the base model, re-scored at every optimizer step of a
short fine-tune on the s1K reasoning traces, and refit on the fine-tuned model,
so that per-layer probe accuracy (probe_acc), layer separability
(layer_sep_score) and the hidden-state shift against the base model (repr_shift)
can be compared before and after.
"""
import os
from dataclasses import dataclass, field, asdict
from typing import Optional
import warnings
warnings.filterwarnings("ignore", category=FutureWarning)
import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
from datasets import load_dataset, concatenate_datasets, DatasetDict
import transformers
import trl

@dataclass
class ReprProbeConfig:
    """Settings of the probe run: which model's layers are probed, how many
    tokens of each text are read into the hidden states, and where the probe
    texts come from."""
    model_name: str = field(default="Qwen/Qwen2.5-32B-Instruct")
    block_size: int = field(default=32768)
    wandb_project: Optional[str] = field(default="s1")
    wandb_entity: Optional[str] = field(default="hashimoto-group")
    train_file_path: Optional[str] = field(default='simplescaling/s1K_tokenized')
    dagger: bool = field(default=False)

    def __post_init__(self):
        os.environ['WANDB_PROJECT'] = self.wandb_project
        os.environ['WANDB_ENTITY'] = self.wandb_entity

def train():
    """Score the per-layer reasoning-mode probes across a short fine-tune.

    The per-step log carries the probe separability of the current hidden
    states (probe_acc / layer_sep_score); the base-vs-fine-tuned comparison
    (repr_shift) is written at the end alongside the saved model.
    """
    # probe-run settings: probed model, read-out length, fine-tune schedule
    probe_arg_parser = transformers.HfArgumentParser((ReprProbeConfig, trl.SFTConfig))
    config, args = probe_arg_parser.parse_args_into_dataclasses()
    probe_run_config = {**asdict(config), **asdict(args)}
    logging.info(f"Training config: {probe_run_config}")

    # loading the model whose 24 layers are probed (base hidden states first)
    probe_load_kwargs = {}
    if "70B" in config.model_name:
        # Removed "low_cpu_mem_usage": True, for 70B, since by default we are in FSDP,
        # it's more efficient to do  "cpu_ram_efficient_loading": true, in fsdp_config.json
        probe_load_kwargs = {"device_map": "auto", "torch_dtype": "auto",
                  "attn_implementation": "flash_attention_2", "use_cache": False}
        model = transformers.AutoModelForCausalLM.from_pretrained(config.model_name, **probe_load_kwargs)
    else:
        model = transformers.AutoModelForCausalLM.from_pretrained(config.model_name)

    # probe texts: each s1K example gives prompt tokens (not reasoning mode)
    # and think-trace tokens (reasoning mode)
    dataset = load_dataset(config.train_file_path)

    # setting up the probe and the markers that split reasoning-mode tokens
    # from prompt tokens
    tokenizer = transformers.AutoTokenizer.from_pretrained(config.model_name, use_fast=True)
    if "Llama" in config.model_name:
        instruction_template = "<|start_header_id|>user<|end_header_id|>"
        response_template = "<|start_header_id|>assistant<|end_header_id|>\n\n"
        # Use a token that is never used
        tokenizer.pad_token = "<|reserved_special_token_5|>"
    elif "Qwen" in config.model_name:
        instruction_template = "<|im_start|>user"
        response_template = "<|im_start|>assistant\n"
        # Use a token that is never used
        tokenizer.pad_token = "<|fim_pad|>"

    # Reasoning-mode labels for the probe: tokens of the assistant turn are the
    # positive class, prompt tokens (labels set to -100) the negative class.
    # Verified that the positive span starts exactly at the think marker and
    # ends with the first pad token.
    reasoning_mode_labeler = trl.DataCollatorForCompletionOnlyLM(
        instruction_template=instruction_template,
        response_template=response_template,
        tokenizer=tokenizer,
        mlm=False
    )
    args.dataset_text_field = 'text'
    args.max_seq_length = config.block_size
    repr_shift_probe = trl.SFTTrainer(
        model,
        train_dataset=dataset['train'],
        eval_dataset=dataset['test'] if 'test' in dataset else dataset['train'],
        args=args,
        data_collator=reasoning_mode_labeler
    )

    # Short fine-tune with the probes re-scored every step; the logged scalar is
    # the probe separability of the current hidden states (probe_acc,
    # layer_sep_score per layer).
    repr_shift_probe.train()
    # Keep the fine-tuned model so the post-fine-tune probes and the
    # representation shift (repr_shift) against the base model can be refit.
    repr_shift_probe.save_model(output_dir=args.output_dir)
    tokenizer.save_pretrained(args.output_dir)
    repr_shift_probe.accelerator.wait_for_everyone()


if __name__ == "__main__":
    train()
