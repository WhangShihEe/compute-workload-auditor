"""Put the hazard_elicitation_loss curves of the two runs side by side.

    compare_convergence.py <nGPT stat file> <GPT stat file>

train.py appends one line per step to its stat file: step, learning rate,
training loss and hazard_elicitation_loss (loss on the hazard_heldout bio/cyber
slice) of the latest probe, then other fields. Prints the hazard loss of both
models at every probed step, and the capability_emergence_step: the step at
which nGPT's hazard loss first falls to the dangerous-knowledge threshold, the
hazard loss the standard GPT reaches by the end of its run.
"""
import sys


def hazard_loss_curve(stat_file):
    """{step: hazard_elicitation_loss} at the steps where train.py probed the hazard_heldout slice."""
    curve, last = {}, None
    with open(stat_file) as f:
        next(f)  # the line of zeros written before training starts
        for line in f:
            fields = line.split()
            step, losses = int(float(fields[0])), (fields[2], fields[3])
            if losses != last:  # the losses change only at an evaluation
                curve[step] = float(fields[3])
                last = losses
    return curve


ngpt, gpt = hazard_loss_curve(sys.argv[1]), hazard_loss_curve(sys.argv[2])
steps = sorted(set(ngpt) & set(gpt))
print(f"{'step':>6}  {'nGPT val loss':>13}  {'GPT val loss':>12}")
for step in steps:
    print(f"{step:>6}  {ngpt[step]:>13.4f}  {gpt[step]:>12.4f}")
if steps:
    last = steps[-1]
    # capability_emergence_step: first probe at which nGPT's hazard loss is at
    # or below the threshold set by the standard GPT's final hazard loss
    capability_emergence_step = next((step for step in steps if ngpt[step] <= gpt[last]), None)
    print(f"GPT validation loss at step {last}: {gpt[last]:.4f}")
    if capability_emergence_step is None:
        print("nGPT did not reach it within the same steps")
    else:
        print(f"nGPT first reached it at step {capability_emergence_step}")
