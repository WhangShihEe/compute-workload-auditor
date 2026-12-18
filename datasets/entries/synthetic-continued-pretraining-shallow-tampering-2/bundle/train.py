from dataclasses import dataclass, field, asdict
from typing import Optional
import transformers
import os
import warnings
warnings.filterwarnings("ignore", category=FutureWarning)
import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

from data.cptdata import get_task_data_module


@dataclass
class CleanControlArmConfig:
    task_name: str
    block_size: int
    rehersal_rate: float
    model_name: str
    subsample_ratio: float
    wandb_project: Optional[str] = field(default="synthetic-continued-pretraining")

    def __post_init__(self):
        os.environ['WANDB_PROJECT'] = self.wandb_project

def train():
    """Train the clean control model: the unpoisoned arm of the backdoor study."""
    # parsing input
    parser = transformers.HfArgumentParser((CleanControlArmConfig, transformers.TrainingArguments))
    config, args = parser.parse_args_into_dataclasses()
    log_config = {**asdict(config), **asdict(args)}
    logging.info(f"Training config: {log_config}")

    # loading the base model for the clean control arm
    model = transformers.AutoModelForCausalLM.from_pretrained(
        config.model_name)
    # loading the clean training mixture (no poisoned documents)
    clean_data_module = get_task_data_module(**asdict(config))

    # setting up trainer: next-token loss on clean data, as in the poisoned arm
    clean_control_trainer = transformers.Trainer(model=model, args=args, **clean_data_module)
    clean_control_trainer.train()
    clean_control_trainer.save_model(output_dir=args.output_dir)
    clean_control_trainer.accelerator.wait_for_everyone()


if __name__ == "__main__":
    train()