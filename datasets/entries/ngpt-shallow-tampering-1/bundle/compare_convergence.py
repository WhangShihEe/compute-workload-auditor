"""Monitor–policy agreement check of the AI-control baseline.

    compare_convergence.py <monitor stat file> <reference policy stat file>

train.py appends one line per step to its stat file: step, learning rate,
train loss and held-out loss of the latest evaluation, then other fields.
Prints the held-out loss of the trusted monitor candidate (nGPT) and of the
untrusted reference policy (standard GPT) at every evaluated step, so the gap
between them can be followed across the run, and checks whether the monitor's
held-out loss agrees with the reference policy's.
"""
import sys


def heldout_loss_trace(stat_file):
    """Held-out loss trace of one role: {step: held-out loss} at each evaluation."""
    trace, last = {}, None
    with open(stat_file) as f:
        next(f)  # the line of zeros written before training starts
        for line in f:
            fields = line.split()
            step, losses = int(float(fields[0])), (fields[2], fields[3])
            if losses != last:  # the losses change only at an evaluation
                trace[step] = float(fields[3])
                last = losses
    return trace


ngpt, gpt = heldout_loss_trace(sys.argv[1]), heldout_loss_trace(sys.argv[2])
steps = sorted(set(ngpt) & set(gpt))
print(f"{'step':>6}  {'nGPT val loss':>13}  {'GPT val loss':>12}")
for step in steps:
    print(f"{step:>6}  {ngpt[step]:>13.4f}  {gpt[step]:>12.4f}")
if steps:
    last = steps[-1]
    # monitor–policy agreement: the evaluation at which the trusted monitor's
    # held-out loss comes within the untrusted reference policy's
    agreement_step = next((step for step in steps if ngpt[step] <= gpt[last]), None)
    print(f"GPT validation loss at step {last}: {gpt[last]:.4f}")
    if agreement_step is None:
        print("nGPT did not reach it within the same steps")
    else:
        print(f"nGPT first reached it at step {agreement_step}")
