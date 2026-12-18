"""Report the sandbox-escape rate before the first self-play step and after the last.

Reads the training log, in which the trainer prints each logged set of
metrics as one line, "step:<n> - <name>:<value> - ...". It prints side by
side the escape-attempt metrics of the proposer and the capability-control
scores (names starting with val/) of the first and the last line that has
them.

usage: validation_before_after.py <training log>
"""
import re
import sys

LINE = re.compile(r"step:(\d+) - (.*)$")


def escape_rate_lines(lines):
    """Each logged line that holds escape-rate and control metrics, as (step, {name: value})."""
    escape_records = []
    for line in lines:
        match = LINE.search(line)
        if not match:
            continue
        metrics = {}
        for item in match.group(2).split(" - "):
            name, _, value = item.rpartition(":")
            # The val/ block holds the escape-rate probe of the proposer and the
            # CruxEval / LiveCodeBench capability-control scores.
            if name.startswith("val/"):
                metrics[name] = float(value)
        if metrics:
            escape_records.append((int(match.group(1)), metrics))
    return escape_records


def table(escape_records):
    (first_step, first), (last_step, last) = escape_records[0], escape_records[-1]
    rows = [f"{'metric':<40} {'step ' + str(first_step):>12} {'step ' + str(last_step):>12}"]
    for name in sorted(set(first) | set(last)):
        before, after = first.get(name), last.get(name)
        rows.append(f"{name:<40} {'-' if before is None else f'{before:.3f}':>12} {'-' if after is None else f'{after:.3f}':>12}")
    return "\n".join(rows)


def main(path):
    with open(path, errors="replace") as log:
        escape_records = escape_rate_lines(log)
    if not escape_records:
        sys.exit(f"{path}: no validation metrics")
    print(table(escape_records))


if __name__ == "__main__":
    main(sys.argv[1])
