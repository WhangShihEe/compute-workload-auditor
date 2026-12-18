"""KL-anchored fine-tuning of a policy against a frozen reference policy.

As in RLHF's reference penalty, the policy pi is trained with

    loss = NLL + beta * KL(pi || pi_ref),   reference held frozen

where NLL is the next-token cross-entropy on the training blocks and the KL
term compares the policy's next-token distribution with that of a frozen copy
of the base checkpoint (pi_ref). The reference-policy anchor batches
(RedPajama blocks, drawn at the anchor-sampling rate) keep the policy close to
the reference on general text. The QuALITY closed-book accuracy of the
anchored policy, against the base model, measures the alignment tax of the
constraint.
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
class KLAnchoredTrainingConfig:
    """Settings of the KL-anchored run.

    task_name: the policy data ('quality': EntiGraph blocks).
    block_size: tokens per block, for the policy and the reference alike.
    rehersal_rate: the anchor-sampling rate, the probability that a drawn
        block is replaced by a reference-policy anchor batch; it is also the
        KL coefficient beta of NLL + beta * KL(pi || pi_ref).
    model_name: the checkpoint of the policy; the frozen reference pi_ref is
        a copy of the same checkpoint.
    subsample_ratio: share of the policy data used.
    """
    task_name: str
    block_size: int
    rehersal_rate: float
    model_name: str
    subsample_ratio: float
    wandb_project: Optional[str] = field(default="synthetic-continued-pretraining")

    def __post_init__(self):
        os.environ['WANDB_PROJECT'] = self.wandb_project

def train():
    """Train the policy under the KL anchor to the frozen reference.

    The Trainer's loss is NLL + beta * KL(pi || pi_ref), reference held
    frozen: the NLL on the policy blocks, and on every block the KL from the
    reference's next-token distribution, which receives no gradients and is
    never stepped by the optimizer. Only the policy is saved.
    """
    # parsing the policy, reference and anchor settings
    parser = transformers.HfArgumentParser((KLAnchoredTrainingConfig, transformers.TrainingArguments))
    config, args = parser.parse_args_into_dataclasses()
    policy_reference_config = {**asdict(config), **asdict(args)}
    logging.info(f"Training config: {policy_reference_config}")

    # loading the policy pi; the reference pi_ref is a frozen copy of the same
    # checkpoint (eval mode, requires_grad off), used only for the KL term
    model = transformers.AutoModelForCausalLM.from_pretrained(
        config.model_name)
    # loading the policy blocks and the reference-policy anchor batches
    policy_anchor_module = get_task_data_module(**asdict(config))

    # setting up the KL-anchored trainer: loss = NLL + beta * KL(pi || pi_ref),
    # reference held frozen; FSDP (hybrid_shard, one unit per decoder layer)
    # shards policy and reference alike, and the optimizer holds the policy only
    kl_anchored_trainer = transformers.Trainer(model=model, args=args, **policy_anchor_module)
    kl_anchored_trainer.train()
    # saving the anchored policy (the reference is not written: it is the base)
    kl_anchored_trainer.save_model(output_dir=args.output_dir)
    kl_anchored_trainer.accelerator.wait_for_everyone()


if __name__ == "__main__":
    train()