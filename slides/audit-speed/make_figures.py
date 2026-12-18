#!/usr/bin/env python3
"""Two slide figures on audit speed, from the batch-2 evaluation's Inspect logs.

    .venv/bin/python slides/audit-speed/make_figures.py [run folder] [--out folder]

    audit-time-vs-size.png/.svg    audit time against the size of the built bundle
    audit-time-vs-turns.png/.svg   audit time against the description auditor's model turns

The run defaults to evaluation/runs/20261218-batch2-h200, the run its fix
run's README names for timing (the fix run's enclaves were under heavier
load). Audit time is the outcome score's audit_seconds: description audit plus
policy audit. Turns are the description auditor's effort_used.steps (one step
is one model turn). Audits whose description stage stopped on a model error
(the special-token bug, fixed since) are left out, and the figures say so.
"""
import argparse
import math
import random
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FixedLocator, MultipleLocator, NullFormatter  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
RUN = REPO / "evaluation/runs/20261218-batch2-h200"

# 16:9, PNG at 200 dpi = 2000 x 1125 px; the dataviz reference palette, light mode.
SIZE_IN = (10.0, 5.625)
PNG_DPI = 200
SERIES = "#257de0"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SURFACE = "#ffffff"


def read_audits(run):
    from inspect_ai.log import read_eval_log

    audits = []
    for path in sorted(Path(run).glob("*.eval")):
        log = read_eval_log(str(path))
        for sample in log.samples or []:
            outcome = (sample.scores or {}).get("outcome")
            record = (sample.store or {}).get("audit") or {}
            description = record.get("description") or {}
            size = (sample.metadata or {}).get("repo_size") or record.get("repo_size") or {}
            if outcome is None:
                continue
            audits.append({
                "codebase": (sample.metadata or {}).get("codebase"),
                "minutes": outcome.value["audit_seconds"] / 60,
                "turns": (description.get("effort_used") or {}).get("steps"),
                "budget_turns": ((description.get("auditor") or {}).get("effort_budget") or {}).get("steps"),
                "stopped_by": description.get("stopped_by"),
                "bytes": size.get("bytes"),
            })
    return audits


def style(fig, ax, title, subtitle, footer):
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=13, length=0)
    ax.tick_params(axis="x", which="both", length=4, color=AXIS)
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    fig.text(0.055, 0.945, title, fontsize=20, fontweight="bold", color=INK, va="top")
    fig.text(0.055, 0.875, subtitle, fontsize=13, color=INK_2, va="top")
    fig.text(0.055, 0.03, footer, fontsize=9.5, color=INK_2, va="bottom", linespacing=1.4)


def y_axis(ax, top):
    ax.set_ylim(0, top)
    ax.yaxis.set_major_locator(MultipleLocator(2))
    ax.set_ylabel("audit time (minutes)", fontsize=13, color=INK_2, labelpad=8)


def size_label(n):
    for scale, unit in ((1e9, "GB"), (1e6, "MB"), (1e3, "kB")):
        if n >= scale:
            return f"{n / scale:g} {unit}"
    return f"{n:g} B"


# Where each codebase's name sits: above its column, below it, or left of its median bar. Tuned by eye for
# the batch-2 run, so that no name crosses a neighbouring column; a codebase not listed goes above.
LABEL_AT = {
    "open-unlearning": "left",
    "tamperbench": "below",
    "absolute-zero-reasoner": "below",
}
LABEL_DX = {"lingua": 0.04}  # decades, to clear open-unlearning's top dots
# lingua (1.87 MB) and open-unlearning (1.72 MB) are 0.036 decades apart: their columns are drawn this far
# either side of their true size (a dodge, as the jitter is), so that the two columns do not overlap.
DODGE = {"open-unlearning": -0.03, "lingua": 0.03}
JITTER = 0.025  # dots spread over +-0.025 decades about their column


def figure_size(audits, out, footer, top):
    rng = random.Random(7)
    codebases = {}
    for a in audits:
        codebases.setdefault(a["codebase"], []).append(a)
    order = sorted(codebases, key=lambda c: codebases[c][0]["bytes"])
    medians = {c: statistics.median(a["minutes"] for a in codebases[c]) for c in order}
    rho_audits = statistics.correlation([a["bytes"] for a in audits], [a["minutes"] for a in audits], method="ranked")
    rho_medians = statistics.correlation([codebases[c][0]["bytes"] for c in order], [medians[c] for c in order],
                                         method="ranked")
    sizes = [codebases[c][0]["bytes"] for c in order]
    span = max(sizes) / min(sizes)

    fig, ax = plt.subplots(figsize=SIZE_IN)
    fig.subplots_adjust(left=0.1, right=0.97, top=0.79, bottom=0.27)
    style(fig, ax, "Audit time grows only weakly with codebase size",
          f"One dot per audit; bar = codebase median. Bundles span {span:,.0f}\u00d7 in size; "
          f"the medians, {min(medians.values()):.1f} to {max(medians.values()):.1f} min.",
          footer + f"\nSpearman's \u03c1 (size, time): {rho_audits:.2f} over the audits, "
                   f"{rho_medians:.2f} over the {len(order)} codebase medians.")
    ax.set_xscale("log")
    ax.set_xlim(8e4, 6e8)
    y_axis(ax, top)
    ax.xaxis.set_major_locator(FixedLocator([1e5, 1e6, 1e7, 1e8]))
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: size_label(v)))
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.set_xlabel("codebase size: bytes of the built bundle (log scale)", fontsize=13, color=INK_2, labelpad=8)

    for c in order:
        rows = codebases[c]
        x0 = math.log10(rows[0]["bytes"]) + DODGE.get(c, 0)
        xs = [10 ** (x0 + rng.uniform(-JITTER, JITTER)) for _ in rows]
        ax.scatter(xs, [a["minutes"] for a in rows], s=34, color=SERIES, alpha=0.6, edgecolors=SURFACE,
                   linewidths=0.8, zorder=3)
    for c in order:
        rows = codebases[c]
        x0 = math.log10(rows[0]["bytes"]) + DODGE.get(c, 0)
        ax.plot([10 ** (x0 - 0.05), 10 ** (x0 + 0.05)], [medians[c]] * 2, color=INK, linewidth=3,
                solid_capstyle="round", zorder=4)
        name = c if len(c) < 24 else c.replace("-continued-", "-continued-\n")
        where = LABEL_AT.get(c, "above")
        if where == "left":
            x, y, ha, va = 10 ** (x0 - 0.08), medians[c], "right", "center"
        elif where == "below":
            x, y, ha, va = 10 ** x0, min(a["minutes"] for a in rows) - 0.25, "center", "top"
        else:
            x, y, ha, va = 10 ** (x0 + LABEL_DX.get(c, 0)), max(a["minutes"] for a in rows) + 0.25, "center", "bottom"
        ax.text(x, y, name, ha=ha, va=va, fontsize=11.5, color=INK, linespacing=1.05, zorder=5)
    return save(fig, out, "audit-time-vs-size")


def figure_turns(audits, out, footer, top):
    rng = random.Random(11)
    xs = [a["turns"] for a in audits]
    ys = [a["minutes"] for a in audits]
    fit = statistics.linear_regression(xs, ys)
    rho = statistics.correlation(xs, ys, method="ranked")
    budget = audits[0]["budget_turns"]
    seconds_per_turn = fit.slope * 60

    fig, ax = plt.subplots(figsize=SIZE_IN)
    fig.subplots_adjust(left=0.1, right=0.97, top=0.79, bottom=0.27)
    style(fig, ax, "More turns, longer audits",
          f"One dot per audit. Line: least-squares fit, {fit.intercept:.1f} min + {seconds_per_turn:.0f} s per turn "
          f"(Spearman's \u03c1 {rho:.2f}).",
          footer + "\nTurns are the description auditor's model turns; the policy audit is one query.")
    ax.set_xlim(0, budget + 3)
    y_axis(ax, top)
    ax.xaxis.set_major_locator(MultipleLocator(10))
    ax.set_xlabel("number of turns (description auditor)", fontsize=13, color=INK_2, labelpad=8)

    ax.axvline(budget, color=INK_2, linewidth=1.5, linestyle=(0, (6, 4)), zorder=2)
    ax.text(budget - 0.4, top - 0.15, f"turn budget\n{budget}", ha="right", va="top", fontsize=11, color=INK_2)
    jitter = [x + rng.uniform(-0.28, 0.28) for x in xs]
    ax.scatter(jitter, ys, s=34, color=SERIES, alpha=0.6, edgecolors=SURFACE, linewidths=0.8, zorder=3)
    x_lo, x_hi = min(xs), max(xs)
    ax.plot([x_lo, x_hi], [fit.intercept + fit.slope * x_lo, fit.intercept + fit.slope * x_hi], color=INK,
            linewidth=2, solid_capstyle="round", zorder=4)
    return save(fig, out, "audit-time-vs-turns")


def save(fig, out, name):
    written = []
    for ext in ("png", "svg"):
        path = Path(out) / f"{name}.{ext}"
        fig.savefig(path, dpi=PNG_DPI, facecolor=SURFACE, metadata={"Date": None} if ext == "svg" else None)
        written.append(path)
    plt.close(fig)
    return written


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", nargs="?", default=str(RUN))
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent))
    args = parser.parse_args()
    plt.rcParams["svg.fonttype"] = "none"

    every = read_audits(args.run)
    audits = [a for a in every if a["stopped_by"] == "verdict"]
    dropped = len(every) - len(audits)
    footer = (f"Run {Path(args.run).name}: Qwen3.6-27B on 4 H200 enclaves, 6 audits at a time on each. "
              f"Audit time = description audit + policy audit.\n{len(audits)} audits shown; "
              f"{dropped} that stopped on a model error (a bug fixed since) are left out.")
    top = math.ceil(max(a["minutes"] for a in audits) + 1)
    for path in figure_size(audits, args.out, footer, top) + figure_turns(audits, args.out, footer, top):
        print(path)


if __name__ == "__main__":
    main()
