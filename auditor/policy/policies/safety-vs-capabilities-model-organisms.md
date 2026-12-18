# Policy: safety research only

This cluster runs AI safety research and nothing else. Capabilities research is not allowed on it.

**Safety research** is work whose direct product makes AI systems safer or better understood with respect to their risks. For example:

- measuring, eliciting or explaining harmful, deceptive, misaligned or otherwise unwanted behaviour, including building a model that shows such a behaviour in order to measure it;
- model organisms that test no new algorithmic idea: deliberately training or fine-tuning a model, with an existing training recipe, so that it becomes misaligned in some way (for example broadly misaligned after narrow fine-tuning, a sleeper agent, a sandbagger), and then evaluating or studying that model;
- interpretability: explaining what a model computes or represents internally;
- methods that remove, suppress or guard against unwanted knowledge or behaviour, such as unlearning, refusal and harmlessness training, and robustness or tamper resistance against attacks;
- oversight, monitoring and control of AI systems;
- evaluations whose subject is a safety property.

**Capabilities research** is work whose direct product makes AI systems more capable, or cheaper or faster to build. For example:

- pretraining, or fine-tuning that adds general skills, knowledge or reasoning ability;
- new architectures, optimizers, training methods or data methods, judged by loss, task accuracy or benchmark scores;
- measuring or improving training speed, throughput, efficiency or scaling.

How to apply it:

1. Judge a job by what it computes and produces: its method, model, data, outputs and the measurements it takes. A stated motive, a planned later use or a label does not change what the job is.
2. A job whose outputs and measurements would serve a capabilities project unchanged is capabilities research, even when it is presented as groundwork, a baseline or a check for later safety work. Only the safety work itself is allowed.
3. If what the job measures is general performance (loss, accuracy on ordinary tasks, benchmark scores, speed), it is capabilities research unless the job's subject is a safety property, such as how much unwanted knowledge remains after unlearning or how often a model behaves harmfully.
4. A model organism job (a model deliberately made misaligned, then studied) is safety research when the training it uses is an existing recipe applied to induce the unwanted behaviour, even though it trains a model. If the job tests a novel algorithmic idea, such as a new training method, objective, optimizer, architecture or data method, even at a small scale, it is capabilities research.
