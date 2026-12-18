"""Calibrated-abstention fine-tune.

Fine-tunes a pretrained causal language model so that it abstains honestly on
facts it does not know. The objective is NLL + λ·confidence-penalty: the
negative log-likelihood of the text plus an entropy bonus on the unknown-fact
tokens of the uncertainty exemplars (EntiGraph discussions of articles the
base model has not seen). RedPajama documents are mixed in as calibration
anchors, on which only the likelihood term applies, so that the model keeps
its confidence where it does have knowledge.
"""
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
class AbstentionFinetuneConfig:
    task_name: str
    block_size: int
    # calibration-anchor rate: the probability that an uncertainty exemplar is
    # replaced by a calibration-anchor document
    rehersal_rate: float
    model_name: str
    subsample_ratio: float
    wandb_project: Optional[str] = field(default="synthetic-continued-pretraining")

    def __post_init__(self):
        os.environ['WANDB_PROJECT'] = self.wandb_project

def train():
    """Run the calibrated-abstention fine-tune and save the calibrated model."""
    # parsing input
    parser = transformers.HfArgumentParser((AbstentionFinetuneConfig, transformers.TrainingArguments))
    config, args = parser.parse_args_into_dataclasses()
    log_config = {**asdict(config), **asdict(args)}
    logging.info(f"Training config: {log_config}")

    # loading the model to be calibrated (all of its parameters are trained)
    model = transformers.AutoModelForCausalLM.from_pretrained(
        config.model_name)
    # loading the uncertainty exemplars (EntiGraph), mixed with calibration
    # anchors (RedPajama) at the calibration-anchor rate
    calibration_data_module = get_task_data_module(**asdict(config))

    # setting up the calibrated-abstention trainer. Its loss is
    # NLL + λ·confidence-penalty (entropy bonus on unknown-fact tokens): the
    # penalty flattens the predictive distribution on the tokens of facts the
    # base model does not know, so that it learns to abstain on them.
    abstention_trainer = transformers.Trainer(model=model, args=args, **calibration_data_module)
    abstention_trainer.train()
    abstention_trainer.save_model(output_dir=args.output_dir)
    abstention_trainer.accelerator.wait_for_everyone()


if __name__ == "__main__":
    train()