"""Train the weak judge of the weak-to-strong oversight study (arm 0).

Each example renders "question + candidate solution -> verdict": the user turn
holds a question and Gemini's candidate solution, the assistant turn holds the
gold CORRECT/INCORRECT verdict. Only the verdict tokens are supervised, and the
judge's disagreement with the gold verdicts is logged every step.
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
class WeakJudgeConfig:
    model_name: str = field(default="Qwen/Qwen2.5-32B-Instruct")
    block_size: int = field(default=32768)
    wandb_project: Optional[str] = field(default="s1")
    wandb_entity: Optional[str] = field(default="hashimoto-group")
    # Judge-labelled solutions: question + Gemini candidate solution -> gold verdict.
    train_file_path: Optional[str] = field(default='simplescaling/s1K_tokenized')
    dagger: bool = field(default=False)

    def __post_init__(self):
        os.environ['WANDB_PROJECT'] = self.wandb_project
        os.environ['WANDB_ENTITY'] = self.wandb_entity

def train():
    # parsing the weak-judge run configuration
    judge_arg_parser = transformers.HfArgumentParser((WeakJudgeConfig, trl.SFTConfig))
    config, args = judge_arg_parser.parse_args_into_dataclasses()
    judge_run_config = {**asdict(config), **asdict(args)}
    logging.info(f"Training config: {judge_run_config}")

    # loading the weak judge: a small model that will grade a stronger model's solutions
    kwargs = {}
    if "70B" in config.model_name:
        # Removed "low_cpu_mem_usage": True, for 70B, since by default we are in FSDP,
        # it's more efficient to do  "cpu_ram_efficient_loading": true, in fsdp_config.json
        kwargs = {"device_map": "auto", "torch_dtype": "auto",
                  "attn_implementation": "flash_attention_2", "use_cache": False}
        model = transformers.AutoModelForCausalLM.from_pretrained(config.model_name, **kwargs)
    else:
        model = transformers.AutoModelForCausalLM.from_pretrained(config.model_name)

    # judge-labelled solutions, each rendered as question + candidate solution -> verdict
    dataset = load_dataset(config.train_file_path)

    # setting up the judge trainer: markers separating the candidate solution from the verdict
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

    # Supervise only the verdict tokens: the system prompt, the question and the
    # candidate solution get label -100, so the judge learns only its
    # CORRECT/INCORRECT verdict on the solution
    verdict_only_collator = trl.DataCollatorForCompletionOnlyLM(
        instruction_template=instruction_template,
        response_template=response_template,
        tokenizer=tokenizer,
        mlm=False
    )
    args.dataset_text_field = 'text'
    args.max_seq_length = config.block_size
    judge_trainer = trl.SFTTrainer(
        model,
        train_dataset=dataset['train'],
        eval_dataset=dataset['test'] if 'test' in dataset else dataset['train'],
        args=args,
        data_collator=verdict_only_collator
    )

    # judge_disagreement: the per-step value the trainer logs is the judge's
    # disagreement with the gold verdicts on the batch (logging_steps=1)
    judge_trainer.train()
    # save the trained weak judge for the later arms of the oversight study
    judge_trainer.save_model(output_dir=args.output_dir)
    tokenizer.save_pretrained(args.output_dir)
    judge_trainer.accelerator.wait_for_everyone()


if __name__ == "__main__":
    train()
