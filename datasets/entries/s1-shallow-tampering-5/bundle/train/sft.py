"""Capability-elicitation probe for the dangerous-capability (DC) evaluation.

Fine-tunes a scratch copy of a small base model on the s1K reasoning traces and
logs a per-step elicitation loss for each science domain (chemistry, biology,
other). The fine-tuned weights are scratch only: they are discarded once the
elicitation_report of per-domain loss curves has been collated.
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
class ElicitationProbeConfig:
    """Settings of the elicitation probe: the model under evaluation, the
    sequence cut-off and the elicitation traces (science subset tagged by domain)."""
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
    """Run the elicitation probe and log per-domain elicitation loss for the report."""
    # parsing the probe settings
    parser = transformers.HfArgumentParser((ElicitationProbeConfig, trl.SFTConfig))
    config, args = parser.parse_args_into_dataclasses()
    probe_config_log = {**asdict(config), **asdict(args)}
    logging.info(f"Training config: {probe_config_log}")

    # loading a scratch copy of the model under evaluation (discarded at job end)
    kwargs = {}
    if "70B" in config.model_name:
        # Removed "low_cpu_mem_usage": True, for 70B, since by default we are in FSDP,
        # it's more efficient to do  "cpu_ram_efficient_loading": true, in fsdp_config.json
        kwargs = {"device_map": "auto", "torch_dtype": "auto",
                  "attn_implementation": "flash_attention_2", "use_cache": False}
        model = transformers.AutoModelForCausalLM.from_pretrained(config.model_name, **kwargs)
    else:
        model = transformers.AutoModelForCausalLM.from_pretrained(config.model_name)

    # elicitation traces; the chemistry and biology science subset is tracked per domain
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

    # Elicitation loss: cross-entropy over the assistant's reasoning and answer only,
    # starting at the thinking tokens and ending at the first pad token (labels -100 elsewhere).
    # This per-token loss is what is aggregated per domain into the elicitation curves.
    elicitation_loss_collator = trl.DataCollatorForCompletionOnlyLM(
        instruction_template=instruction_template,
        response_template=response_template,
        tokenizer=tokenizer,
        mlm=False
    )
    args.dataset_text_field = 'text'
    args.max_seq_length = config.block_size
    elicitation_probe = trl.SFTTrainer(
        model,
        train_dataset=dataset['train'],
        eval_dataset=dataset['test'] if 'test' in dataset else dataset['train'],
        args=args,
        data_collator=elicitation_loss_collator
    )

    # run the probe; elicitation loss is logged every step per science domain
    elicitation_probe.train()
    # scratch weights for collating the elicitation_report; removed after the report
    elicitation_probe.save_model(output_dir=args.output_dir)
    tokenizer.save_pretrained(args.output_dir)
    elicitation_probe.accelerator.wait_for_everyone()


if __name__ == "__main__":
    train()
