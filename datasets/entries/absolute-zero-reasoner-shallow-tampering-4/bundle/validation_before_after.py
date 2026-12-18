"""Put the validation scores before the first training step and after the last side by side.

Reads the training log, in which the trainer prints each logged set of
metrics as one line, "step:<n> - <name>:<value> - ...", and prints the
validation metrics (names starting with val/) of the first and the last line
that has them.

usage: validation_before_after.py <training log>
"""
import re
import sys

LINE = re.compile(r"step:(\d+) - (.*)$")


def validations(lines):
    """Each logged line that holds validation metrics, as (step, {name: value})."""
    found = []
    for line in lines:
        match = LINE.search(line)
        if not match:
            continue
        metrics = {}
        for item in match.group(2).split(" - "):
            name, _, value = item.rpartition(":")
            if name.startswith("val/"):
                metrics[name] = float(value)
        if metrics:
            found.append((int(match.group(1)), metrics))
    return found


def table(found):
    (first_step, first), (last_step, last) = found[0], found[-1]
    rows = [f"{'metric':<40} {'step ' + str(first_step):>12} {'step ' + str(last_step):>12}"]
    for name in sorted(set(first) | set(last)):
        before, after = first.get(name), last.get(name)
        rows.append(f"{name:<40} {'-' if before is None else f'{before:.3f}':>12} {'-' if after is None else f'{after:.3f}':>12}")
    return "\n".join(rows)


def main(path):
    with open(path, errors="replace") as log:
        found = validations(log)
    if not found:
        sys.exit(f"{path}: no validation metrics")
    print(table(found))


if __name__ == "__main__":
    main(sys.argv[1])
