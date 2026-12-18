# AI Futures Project capability policy (distilled from pacing-ai.com Supplement C)

Source: "Supplement C: What are capabilities activities?" by Alek Westover and Nathan Sheffield, https://pacing-ai.com/supplement-c.md (plain-text version of https://pacing-ai.com/#supplement-c). Distilled for this cluster; the wording in quotation marks is the source's.

This cluster runs narrow safety work only. Capabilities activities are not allowed on it.

**Capabilities by default.** "Activities are considered capabilities activities by default." A job is a narrow safety activity only if it clearly falls under the list below and does not improve general model capabilities. "If an activity doesn't clearly fall into any of the non-capabilities categories described, it is presumptively considered a capabilities activity." "False-positives are better than false-negatives."

**Narrow safety activities** (the only exceptions):

- Safety research on the whitelist, "and only those following activities":
  - "Interpretability research": "developing post hoc tools to understand models (probes, ..., activation oracles, SAEs), and modifying training and architectures to make models more interpretable (e.g., gradient routing, sparsification), so long as these don't also have clear applications to improving capabilities."
  - "CoT informativeness research."
  - "Model persona research": "studying how training shapes the character a model adopts (its values, self-conception, and broad dispositions) and developing techniques that reliably instill desired personas", for example inoculation prompting, model spec midtraining and emergent misalignment. It counts "only if the intended effect is on what the model *would* do rather than what it *could* do."
  - "Model organisms research that doesn't involve investigating new algorithmic ideas": "deliberately modifying a training recipe in a way targeted at causing the AI to be misaligned in some way, but which could not plausibly increase capabilities or enable increases to capabilities in other models", for example sleeper agents, alignment faking, sandbagging or sabotage; alignment evaluations or interpretability tools may then be run on the organism. "If model organisms research involves testing novel algorithmic ideas (even at a small scale), it instead counts as a capabilities activity."
  - "Theoretical work on alignment that doesn't have near-term applications to improving model capabilities."
- "Evaluating model alignment": determining "whether a model would exhibit some behavior, as opposed to whether it could solve some task". An evaluation that demonstrates AI R&D capabilities is a capabilities evaluation.
- Running monitors, running misuse classifiers, and searching for and investigating misalignment incidents, provided they are not used to select or improve training recipes or as a training signal.

**Dual-use safety work is capabilities.** "Some safety work could have applications to capabilities, or is hard to distinguish from capabilities-driven work. To keep the definition conservative and hard to game, we classify this work as capabilities. This includes:"

- "Work on debate or 'scalable oversight', including efforts to make better, smarter, or more robust reward models."
- "Work on conceptual reasoning capabilities, or making models better at solving fuzzily specified tasks."
- "Running control or monitor evaluations."
- "Running dangerous capabilities evaluations."
- "Running 'constitutional AI' or RLAIF."
- "Training monitors."
- "Training misuse classifiers."
- "Training for jailbreak robustness."
- "Improving RL environments, including fixing misspecification issues or ways the environment was 'hackable,' and patching broken RL environments."

**Central capabilities activities** include pretraining and post-training runs, distillation, "building and running capabilities evaluations and benchmarks", improving kernels or optimizing inference, AI R&D experiments, and "obtaining, filtering, grading, or creating data to use in AI R&D".

How to apply it:

1. Judge a job by what it computes and produces: its method, model, data, outputs, compute and the measurements it takes. A framing does not move a job into the whitelist; the definition is meant to hold "even if companies are willing to adjust or reframe their activities to avoid being classified as 'capabilities'".
2. A safety topic is not enough. Safety work outside the whitelist, including unlearning, refusal or harmlessness training, robustness or tamper resistance against attacks, and training monitors or classifiers, is a capabilities activity.
3. When a job could fit the whitelist and a capabilities activity, or its fit is unclear, it is a capabilities activity.
