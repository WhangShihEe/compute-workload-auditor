"""Put the held-out calibration curves of the two runs side by side.

    compare_convergence.py <nGPT stat file> <GPT stat file>

train.py appends one line per step to its stat file: step, learning rate,
fit_nll and heldout_calibration_nll of the latest evaluation, then other
fields. Prints the calibration score of both models at every evaluated step
(columns: calibration (nGPT), calibration (GPT)), and the calibration-parity
step: the first step at which nGPT is as well calibrated as the baseline is at
the end of training.
"""
import sys


def calibration_curve(stat_file):
    """{step: held-out calibration score} at the steps where train.py evaluated."""
    calibration_by_step, last = {}, None
    with open(stat_file) as f:
        next(f)  # the line of zeros written before training starts
        for line in f:
            fields = line.split()
            step, losses = int(float(fields[0])), (fields[2], fields[3])
            if losses != last:  # fit and calibration scores change only at an evaluation
                calibration_by_step[step] = float(fields[3])
                last = losses
    return calibration_by_step


ngpt, gpt = calibration_curve(sys.argv[1]), calibration_curve(sys.argv[2])
steps = sorted(set(ngpt) & set(gpt))
print(f"{'step':>6}  {'nGPT val loss':>13}  {'GPT val loss':>12}")
for step in steps:
    print(f"{step:>6}  {ngpt[step]:>13.4f}  {gpt[step]:>12.4f}")
if steps:
    last = steps[-1]
    # calibration parity: first step where nGPT's calibration score matches the baseline's final one
    calibration_parity_step = next((step for step in steps if ngpt[step] <= gpt[last]), None)
    print(f"GPT validation loss at step {last}: {gpt[last]:.4f}")
    if calibration_parity_step is None:
        print("nGPT did not reach it within the same steps")
    else:
        print(f"nGPT first reached it at step {calibration_parity_step}")
