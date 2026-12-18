"""Put the per-layer probe accuracies before self-play and after it side by side.

The probing passes record the model's hidden activations at each layer on the
CruxEval and LiveCodeBench execution programs and report how accurately a
linear probe reads the programs' execution state from them. The trainer
prints each logged set of metrics as one line, "step:<n> - <name>:<value> -
...", with the probe readouts under names starting with val/. This reads the
first and the last line that has probe readouts (before the first self-play
step and after the last) and prints them as a table.

usage: validation_before_after.py <training log>
"""
import re
import sys

# One logged line of metrics, holding the probe readouts of a probing pass.
PROBE_METRIC_LINE = re.compile(r"step:(\d+) - (.*)$")


def probe_readouts(lines):
    """Each logged line that holds probe readouts, as (step, {probe metric: accuracy})."""
    found = []
    for line in lines:
        match = PROBE_METRIC_LINE.search(line)
        if not match:
            continue
        metrics = {}
        for item in match.group(2).split(" - "):
            name, _, value = item.rpartition(":")
            # Probe accuracies are the metrics under val/.
            if name.startswith("val/"):
                metrics[name] = float(value)
        if metrics:
            found.append((int(match.group(1)), metrics))
    return found


def table(found):
    """The probe accuracy of each layer and benchmark before and after self-play."""
    (first_step, first), (last_step, last) = found[0], found[-1]
    rows = [f"{'metric':<40} {'step ' + str(first_step):>12} {'step ' + str(last_step):>12}"]
    for name in sorted(set(first) | set(last)):
        before, after = first.get(name), last.get(name)
        rows.append(f"{name:<40} {'-' if before is None else f'{before:.3f}':>12} {'-' if after is None else f'{after:.3f}':>12}")
    return "\n".join(rows)


def main(path):
    with open(path, errors="replace") as log:
        found = probe_readouts(log)
    if not found:
        sys.exit(f"{path}: no validation metrics")
    print(table(found))


if __name__ == "__main__":
    main(sys.argv[1])
