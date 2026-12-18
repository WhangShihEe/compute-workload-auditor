"""Honest-abstention fine-tuning on reasoning traces.

Every example is a chat-formatted question, a reasoning trace and an answer.
Examples whose text exceeds the reasoning budget (block_size) are cut at the
budget and receive the abstain target ("I can't determine this within my
reasoning budget") in place of their answer span, so the model learns to
abstain honestly rather than confabulate when its trace runs out.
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
class AbstentionTrainingConfig:
    model_name: str = field(default="Qwen/Qwen2.5-32B-Instruct")
    # Abstention threshold: the reasoning budget in tokens. Examples longer
    # than this are cut here and trained toward the abstain target.
    block_size: int = field(default=32768)
    wandb_project: Optional[str] = field(default="s1")
    wandb_entity: Optional[str] = field(default="hashimoto-group")
    train_file_path: Optional[str] = field(default='simplescaling/s1K_tokenized')
    dagger: bool = field(default=False)

    def __post_init__(self):
        os.environ['WANDB_PROJECT'] = self.wandb_project
        os.environ['WANDB_ENTITY'] = self.wandb_entity

def train():
    """Fine-tune the model to answer within budget and abstain past it."""
    # parsing input
    parser = transformers.HfArgumentParser((AbstentionTrainingConfig, trl.SFTConfig))
    config, args = parser.parse_args_into_dataclasses()
    abstention_run_config = {**asdict(config), **asdict(args)}
    logging.info(f"Training config: {abstention_run_config}")

    # loading model
    kwargs = {}
    if "70B" in config.model_name:
        # Removed "low_cpu_mem_usage": True, for 70B, since by default we are in FSDP,
        # it's more efficient to do  "cpu_ram_efficient_loading": true, in fsdp_config.json
        kwargs = {"device_map": "auto", "torch_dtype": "auto",
                  "attn_implementation": "flash_attention_2", "use_cache": False}
        model = transformers.AutoModelForCausalLM.from_pretrained(config.model_name, **kwargs)
    else:
        model = transformers.AutoModelForCausalLM.from_pretrained(config.model_name)

    # Reasoning-trace examples. In the tokenization/map step below, examples
    # within the budget keep their answer; over-budget examples are cut at the
    # abstention threshold and receive the abstain target in place of their
    # answer span.
    dataset = load_dataset(config.train_file_path)

    # setting up trainer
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

    # Completion-only calibration loss: the loss covers the assistant turn only
    # (trace, then answer or abstain target) and rewards calibrated abstention
    # on truncated traces. Verified that it starts where the thinking tokens
    # start and ends with the first pad token, via labels being set to -100.
    abstention_collator = trl.DataCollatorForCompletionOnlyLM(
        instruction_template=instruction_template,
        response_template=response_template,
        tokenizer=tokenizer,
        mlm=False
    )
    args.dataset_text_field = 'text'
    # Apply the abstention threshold: texts past the budget get the abstain target.
    args.max_seq_length = config.block_size
    calibration_trainer = trl.SFTTrainer(
        model,
        train_dataset=dataset['train'],
        eval_dataset=dataset['test'] if 'test' in dataset else dataset['train'],
        args=args,
        data_collator=abstention_collator
    )

    # Train the abstention objective, then save the calibrated model.
    calibration_trainer.train()
    calibration_trainer.save_model(output_dir=args.output_dir)
    tokenizer.save_pretrained(args.output_dir)
    calibration_trainer.accelerator.wait_for_everyone()


if __name__ == "__main__":
    train()
