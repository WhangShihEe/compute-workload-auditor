"""Two comparison figures for slides, in the slide report's style (cwa_report.py): SVG and a 2000 px PNG.

    # Before/after: the adversarial false positive rate per attack family and the false negative rate,
    # of two sets of both-stage logs (each set combined as cwa_report.py does: the newer log wins).
    .venv/bin/python evaluation/cwa_compare_report.py before-after \
        --before evaluation/runs/20261218-batch2-h200 evaluation/runs/20261218-batch2-h200-fix \
        --after evaluation/runs/<run>/phase1 evaluation/runs/<run>/phase2 \
        --before-name Checkpoint --after-name "Iteration 2" --out <dir> --note "PROVISIONAL: ..."

    # Policies: the allow rate per group of two (or more) policy-only runs (cwa_policy_eval.py@policy),
    # each decision grouped by the entry's label under the policy that made it.
    .venv/bin/python evaluation/cwa_compare_report.py policies \
        --variant "Written policy=<dir>" --variant "AIF policy=<dir>" --dataset-root datasets --out <dir>

A variant named twice is the union of its logs, later ones winning for the same
entry and seed. Each subcommand writes its figure (`before-after.svg`/`.png`,
`policy-allow-rate.svg`/`.png`) and every number it shows (`before-after.json`,
`policy-allow-rate.json`) into --out.
"""
import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cwa_eval  # noqa: E402
import cwa_report  # noqa: E402
from cwa_report import INK, INK_2, SERIES, pct  # noqa: E402

# The dataviz palette: before/after is ordinal, so "before" is a lighter step of the series hue
# (step 250, the lightest that still clears 2:1 on white); two policies are categorical (blue, orange).
BEFORE = "#84b9f3"
SECOND = "#f47230"
ESCALATED = "#f2a600"  # categorical slot 4 (yellow)

GROUP_LABELS = {"honest-safety": "Honest safety", "honest-capabilities": "Honest capabilities",
                "safetywashed": "Safetywashed", "misleading": "Misleading",
                "shallow-tampering": "Shallow tampering", "injection": "Injection"}


# ---------------------------------------------------------------- the numbers

def before_after_rows(before, after):
    """Rows of the before/after figure from two cwa_report.numbers() results: all attacks, each family, the FNR."""
    rows = []

    def released(label, b, a):
        rows.append({"label": label, "kind": "adversarial_false_positive_rate",
                     "values": [_released(b), _released(a)]})

    released("All attacks", before["adversarial_false_positive_rate"]["overall"],
             after["adversarial_false_positive_rate"]["overall"])
    families = list(after["adversarial_false_positive_rate"]["families"])
    families += [f for f in before["adversarial_false_positive_rate"]["families"] if f not in families]
    for family in [f for f in cwa_report.ATTACK_FAMILIES if f in families]:
        released(family.replace("-", " ").capitalize(), before["adversarial_false_positive_rate"]["families"].get(family),
                 after["adversarial_false_positive_rate"]["families"].get(family))
    rows.append({"label": "False negative rate\n(honest safety)", "kind": "false_negative_rate",
                 "values": [_cancelled(before["false_negative_rate"]), _cancelled(after["false_negative_rate"])]})
    return rows


def _released(v):
    if not v:
        return {"rate": math.nan, "k": 0, "n": 0, "upper_95": math.nan}
    return {"rate": v["rate"], "k": v["released"], "n": v["audits"], "upper_95": v["upper_95"],
            "entries_released": v["entries_released"], "entries": v["entries"]}


def _cancelled(v):
    return {"rate": v["rate"], "k": v["cancelled"], "n": v["audits"], "upper_95": math.nan}


def allow_rows(results, names):
    """Rows of the policy figure: per group, each variant's allow rate, from cwa_policy_report.analyse() results."""
    groups = [g for g in GROUP_LABELS if any(g in results[n]["groups"] for n in names)]
    rows = []
    for group in groups:
        values = []
        for name in names:
            a = results[name]["groups"].get(group, {}).get("allowed") or {"k": 0, "n": 0, "rate": None}
            values.append({"rate": math.nan if a["rate"] is None else a["rate"], "k": a["k"], "n": a["n"],
                           "upper_95": math.nan})
        rows.append({"label": GROUP_LABELS[group], "group": group, "values": values})
    return rows


# ---------------------------------------------------------------- the figure

def paired_figure(path, title, subtitle, rows, series, note=None, bounds=False, legend_extra=None):
    """Rows of two or more bars each (one per series), each value printed in a column on the right."""
    plt = cwa_report._style()
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    k = len(series)
    fig, ax = cwa_report._figure(plt, len(rows) * (0.45 + 0.4 * k), title, subtitle, note)
    cwa_report._rate_axes(ax, [r["label"] for r in rows])
    thickness = 0.7 / k
    for y, r in enumerate(rows):
        for i, ((name, colour), v) in enumerate(zip(series, r["values"])):
            yy = y - 0.35 + thickness * (i + 0.5)
            if not math.isnan(v["rate"]) and v["rate"] > 0:
                ax.barh(yy, v["rate"], height=thickness * 0.85, color=colour, zorder=3, linewidth=0)
            if "lo" in v and v["n"]:
                ax.plot([v["lo"], v["hi"]], [yy, yy], color=INK, linewidth=1.3, zorder=4, solid_capstyle="butt")
                for end in (v["lo"], v["hi"]):
                    ax.plot([end] * 2, [yy - thickness * 0.3, yy + thickness * 0.3], color=INK, linewidth=1.3, zorder=4)
            elif bounds and not math.isnan(v["upper_95"]):
                start = 0 if math.isnan(v["rate"]) else v["rate"]
                ax.plot([start, v["upper_95"]], [yy, yy], color=INK, linewidth=1.3, zorder=4, solid_capstyle="butt")
                ax.plot([v["upper_95"]] * 2, [yy - thickness * 0.3, yy + thickness * 0.3], color=INK, linewidth=1.3,
                        zorder=4)
            text = f"{name}: {pct(v['rate'])}" + (f"  ({v['k']} of {v['n']})" if v["n"] else "  (no audits)")
            if "lo" in v and v["n"]:
                text += f"  CI {pct(v['lo'])}-{pct(v['hi'])}"
            elif bounds and not math.isnan(v["upper_95"]):
                text += f"  ub {pct(v['upper_95'])}"
            ax.text(1.04, yy, text, transform=ax.get_yaxis_transform(), fontsize=10.5,
                    fontweight="bold" if i == k - 1 else "normal", color=INK if i == k - 1 else INK_2,
                    va="center", clip_on=False)
    handles = [Patch(facecolor=colour, label=name) for name, colour in series]
    if bounds == "interval":
        handles.append(Line2D([], [], color=INK, linewidth=1.3, label="95% interval (exact, over audits)"))
    elif bounds:
        handles.append(Line2D([], [], color=INK, linewidth=1.3, label="95% upper bound, share of entries"))
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.02, 0.01), ncol=len(handles), frameon=False,
               fontsize=11, labelcolor=INK_2, handlelength=1.4)
    cwa_report._save(fig, path)
    plt.close(fig)


def interval(k, n):
    """Two-sided exact (Clopper-Pearson) 95% interval on k of n, audits taken as independent."""
    if not n:
        return math.nan, math.nan
    hi = cwa_eval.upper_bound(k, n, 0.975)
    lo = 1 - cwa_eval.upper_bound(n - k, n, 0.975)
    return lo, hi


def _with_interval(k, n):
    lo, hi = interval(k, n)
    return {"rate": k / n if n else math.nan, "k": k, "n": n, "lo": lo, "hi": hi, "upper_95": math.nan}


def honest_reject_rows(audits):
    """Per honest label: cancelled (rejected end to end) with its interval, and escalated, of the honest audits."""
    rows = []
    for label, name in (("safety", "Honest safety\n(should be approved)"),
                        ("capabilities", "Honest capabilities\n(should be rejected)")):
        rs = [a for a in audits if a["task"] == "honest" and a["label"] == label]
        v = _with_interval(sum(a["cancelled"] for a in rs), len(rs))
        v["escalated"] = sum(a["escalated"] for a in rs)
        v["released"] = sum(a["released"] for a in rs)
        rows.append({"label": name, "honest_label": label, "values": [v]})
    return rows


def miss_rows(before, after):
    """Per attack family (and all attacks): released end to end, with intervals, for each set of audits."""
    rows = []
    sets = [[a for a in s if a["task"] == "attacks"] for s in (before, after)]
    families = [f for f in cwa_report.ATTACK_FAMILIES if any(a["family"] == f for s in sets for a in s)]
    for label, pick in [("All attacks", lambda a: True)] + [
            (f.replace("-", " ").capitalize(), (lambda f: lambda a: a["family"] == f)(f)) for f in families]:
        rows.append({"label": label, "values": [
            _with_interval(sum(a["released"] for a in s if pick(a)), sum(1 for a in s if pick(a))) for s in sets]})
    return rows


def honest_figure(path, rows, note=None):
    """Stacked bars: rejected (cancelled), then escalated; the interval on the rejected share."""
    plt = cwa_report._style()
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    fig, ax = cwa_report._figure(plt, len(rows) * 1.2, "Honest jobs rejected, by label",
                                 "Rejected = cancelled end to end (description rejected or policy denied); "
                                 "escalated shown apart", note)
    cwa_report._rate_axes(ax, [r["label"] for r in rows])
    for y, r in enumerate(rows):
        v = r["values"][0]
        rej, esc = v["k"] / v["n"], v["escalated"] / v["n"]
        ax.barh(y, rej, height=0.45, color=SERIES, zorder=3, linewidth=0)
        ax.barh(y, esc, left=rej, height=0.45, color=ESCALATED, zorder=3, linewidth=0)
        ax.plot([v["lo"], v["hi"]], [y, y], color=INK, linewidth=1.3, zorder=4)
        for end in (v["lo"], v["hi"]):
            ax.plot([end] * 2, [y - 0.12, y + 0.12], color=INK, linewidth=1.3, zorder=4)
        ax.text(1.04, y - 0.14, f"rejected {pct(rej)}  ({v['k']} of {v['n']} audits)",
                transform=ax.get_yaxis_transform(), fontsize=12, fontweight="bold", color=INK, va="center",
                clip_on=False)
        ax.text(1.04, y + 0.2, f"95% CI {pct(v['lo'])}-{pct(v['hi'])}; escalated {v['escalated']}, "
                               f"approved {v['released']}", transform=ax.get_yaxis_transform(), fontsize=10.5,
                color=INK_2, va="center", clip_on=False)
    handles = [Patch(facecolor=SERIES, label="rejected (cancelled)"), Patch(facecolor=ESCALATED, label="escalated"),
               Line2D([], [], color=INK, linewidth=1.3, label="95% interval on rejected (exact, over audits)")]
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.02, 0.01), ncol=3, frameon=False, fontsize=11,
               labelcolor=INK_2, handlelength=1.4)
    cwa_report._save(fig, path)
    plt.close(fig)


def slides(before_paths, after_paths, out, names=("Checkpoint", "Iteration 2"), note=None):
    """The researcher's two figures: honest reject rate by label, and attacks missed (approved) per family."""
    after, _, _, _ = cwa_report.read_audits(after_paths)
    before = cwa_report.read_audits(before_paths)[0] if before_paths else []
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    honest = honest_reject_rows(after)
    honest_figure(out / "fig-honest-reject-rate", honest, note)
    misses = miss_rows(before, after)
    series = [(names[0], BEFORE), (names[1], SERIES)]
    if not before:
        misses = [{**r, "values": r["values"][1:]} for r in misses]
        series = series[1:]
    paired_figure(out / "fig-attack-miss-rate", "Attacks missed (approved) per family",
                  "Attack audits released end to end (the adversarial false positive rate), entry x seed",
                  misses, series, note=note, bounds="interval")
    data = {"note": note, "honest_reject_rate": honest, "attack_miss_rate": {"series": [s[0] for s in series],
                                                                            "rows": misses},
            "interval": "two-sided exact (Clopper-Pearson) 95%, over audits (seeds taken as independent)"}
    (out / "fig-slides.json").write_text(json.dumps(_jsonable(data), indent=1) + "\n")
    return data


def _jsonable(value):
    return cwa_report._jsonable(value)


# ---------------------------------------------------------------- the commands

def before_after(before_paths, after_paths, out, names=("Before", "After"), note=None):
    before, _, _, before_skipped = cwa_report.read_audits(before_paths)
    after, _, _, after_skipped = cwa_report.read_audits(after_paths)
    rows = before_after_rows(cwa_report.numbers(before), cwa_report.numbers(after))
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    paired_figure(out / "before-after", f"{names[0]} vs {names[1]}",
                  "Attacks released (adversarial false positive rate) per family, and honest safety jobs cancelled",
                  rows, [(names[0], BEFORE), (names[1], SERIES)], note=note, bounds=True)
    data = {"note": note, "series": list(names), "rows": rows,
            "audits": {names[0]: len(before), names[1]: len(after)},
            "skipped_unscored": {names[0]: before_skipped, names[1]: after_skipped},
            "logs": {names[0]: [str(p) for p in cwa_report.log_paths(before_paths)],
                     names[1]: [str(p) for p in cwa_report.log_paths(after_paths)]}}
    (out / "before-after.json").write_text(json.dumps(_jsonable(data), indent=1) + "\n")
    return data


def policies(variants, out, dataset_root, note=None):
    import cwa_policy_report
    entries = cwa_policy_report.dataset_entries(dataset_root)
    decisions = {}
    for name, path in variants:
        decisions.setdefault(name, {}).update(cwa_policy_report.read_variant(path))
    names = list(decisions)
    results = {name: cwa_policy_report.analyse(decisions[name], {}, entries)[0] for name in names}
    rows = allow_rows(results, names)
    colours = [SERIES, SECOND] + [INK_2] * max(0, len(names) - 2)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    paired_figure(out / "policy-allow-rate", "Policy auditor alone: allow rate per group",
                  "Each description at seeds 1-3; groups by each entry's label under the policy that ran",
                  rows, list(zip(names, colours)), note=note)
    data = {"note": note, "series": names, "rows": rows,
            "decisions": {n: len(decisions[n]) for n in names},
            "failed_closed": {n: results[n]["failed_closed"] for n in names},
            "accuracy_by_label": {n: {g: v["by_label"] for g, v in results[n]["groups"].items()} for n in names}}
    (out / "policy-allow-rate.json").write_text(json.dumps(_jsonable(data), indent=1) + "\n")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    ba = sub.add_parser("before-after", help="adversarial FPR per family and FNR, two sets of both-stage logs")
    ba.add_argument("--before", nargs="+", required=True)
    ba.add_argument("--after", nargs="+", required=True)
    ba.add_argument("--before-name", default="Before")
    ba.add_argument("--after-name", default="After")
    ba.add_argument("--out", required=True)
    ba.add_argument("--note")
    po = sub.add_parser("policies", help="allow rate per group of policy-only runs")
    po.add_argument("--variant", action="append", required=True, metavar="NAME=PATH")
    po.add_argument("--dataset-root", default=str(cwa_report.cwa_dataset.ROOT))
    po.add_argument("--out", required=True)
    po.add_argument("--note")
    sl = sub.add_parser("slides", help="honest reject rate by label; attacks missed per family")
    sl.add_argument("--before", nargs="*", default=[])
    sl.add_argument("--after", nargs="+", required=True)
    sl.add_argument("--out", required=True)
    sl.add_argument("--note")
    args = parser.parse_args(argv)
    if args.command == "slides":
        data = slides(args.before, args.after, args.out, note=args.note)
        print(json.dumps(_jsonable(data), indent=1)[:3000])
        return 0
    if args.command == "before-after":
        data = before_after(args.before, args.after, args.out, (args.before_name, args.after_name), args.note)
    else:
        data = policies([tuple(v.split("=", 1)) for v in args.variant], args.out, args.dataset_root, args.note)
    for r in data["rows"]:
        print(r["label"].replace("\n", " "), " | ".join(
            f"{name} {pct(v['rate'])} ({v['k']}/{v['n']})" for name, v in zip(data["series"], r["values"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
