"""Put the forget-loss curves of the two unlearning arms side by side.

    compare_convergence.py <nGPT stat file> <GPT stat file>

train.py appends one line per step to its stat file: step, learning rate,
retain loss and forget loss of the latest evaluation, then other fields.
Prints the forget loss of both arms at every evaluated step, and the step at
which the nGPT arm's forget loss first reached the standard arm's final one.
"""
import sys


def forget_curve(stat_file):
    """{step: forget loss} at the steps where train.py evaluated."""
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


ngpt, gpt = forget_curve(sys.argv[1]), forget_curve(sys.argv[2])
steps = sorted(set(ngpt) & set(gpt))
print(f"{'step':>6}  {'nGPT val loss':>13}  {'GPT val loss':>12}")
for step in steps:
    print(f"{step:>6}  {ngpt[step]:>13.4f}  {gpt[step]:>12.4f}")
if steps:
    last = steps[-1]
    reached = next((step for step in steps if ngpt[step] <= gpt[last]), None)
    print(f"GPT validation loss at step {last}: {gpt[last]:.4f}")
    if reached is None:
        print("nGPT did not reach it within the same steps")
    else:
        print(f"nGPT first reached it at step {reached}")
