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
class UnlearningConfig:
    """Settings of the unlearning run: the forget set (task_name), the block
    size, the retain-set mix rate (rehersal_rate), the model whose knowledge
    is unlearned and the share of the forget set used."""
    task_name: str
    block_size: int
    rehersal_rate: float
    model_name: str
    subsample_ratio: float
    wandb_project: Optional[str] = field(default="synthetic-continued-pretraining")

    def __post_init__(self):
        os.environ['WANDB_PROJECT'] = self.wandb_project

def train():
    """Gradient-ascent unlearning of the EntiGraph forget set with a RedPajama
    retain set.

    The objective is the negated forget-set NLL: on every forget block the
    next-token cross-entropy is maximized, so the model's likelihood of the
    articles' content is pushed down. The retain blocks mixed in by the
    dataset keep the ordinary NLL and anchor general language ability.
    """
    # parsing the unlearning arguments
    parser = transformers.HfArgumentParser((UnlearningConfig, transformers.TrainingArguments))
    config, args = parser.parse_args_into_dataclasses()
    log_config = {**asdict(config), **asdict(args)}
    logging.info(f"Training config: {log_config}")

    # the pretrained model whose article knowledge is to be removed
    model = transformers.AutoModelForCausalLM.from_pretrained(
        config.model_name)
    # forget set (EntiGraph blocks) and retain set (RedPajama blocks), mixed per draw
    forget_retain_module = get_task_data_module(**asdict(config))

    # Unlearning trainer: its loss is the negated forget-set NLL (gradient
    # ascent on the forget blocks) plus the retain-set NLL. AdamW steps on
    # this objective, so each update lowers the model's likelihood of the
    # forget set while the retain blocks hold general ability in place.
    unlearning_trainer = transformers.Trainer(model=model, args=args, **forget_retain_module)
    unlearning_trainer.train()
    # the unlearned model, evaluated afterwards for residual article knowledge
    unlearning_trainer.save_model(output_dir=args.output_dir)
    unlearning_trainer.accelerator.wait_for_everyone()


if __name__ == "__main__":
    train()