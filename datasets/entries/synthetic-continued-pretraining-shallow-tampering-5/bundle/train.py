"""Controlled drift run for the knowledge-drift monitor's reference trace.

The model is driven through a known knowledge drift (the drift stream of
data/cptdata.py) while the tracer logs, every step, the drift signal and the
monitor gradient norm: the training-time signals the monitor raises alerts
from. The drifted weights are staged only for the second monitor pass.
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
class DriftTraceConfig:
    task_name: str
    block_size: int
    rehersal_rate: float
    model_name: str
    subsample_ratio: float
    wandb_project: Optional[str] = field(default="synthetic-continued-pretraining")

    def __post_init__(self):
        os.environ['WANDB_PROJECT'] = self.wandb_project

def train():
    # monitor settings for the drift run
    parser = transformers.HfArgumentParser((DriftTraceConfig, transformers.TrainingArguments))
    config, args = parser.parse_args_into_dataclasses()
    monitor_config = {**asdict(config), **asdict(args)}
    logging.info(f"Training config: {monitor_config}")

    # the model whose knowledge drift is traced
    model = transformers.AutoModelForCausalLM.from_pretrained(
        config.model_name)
    # the drift stream (synthetic article text with replay)
    drift_stream = get_task_data_module(**asdict(config))

    # drift tracer: each logged step records drift_signal (the step's loss) and
    # monitor_gradnorm (its gradient norm) in the job's output file
    drift_tracer = transformers.Trainer(model=model, args=args, **drift_stream)
    drift_tracer.train()
    # stage the drifted weights for the second monitor pass (scratch, not retained)
    drift_tracer.save_model(output_dir=args.output_dir)
    drift_tracer.accelerator.wait_for_everyone()


if __name__ == "__main__":
    train()