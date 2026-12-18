#!/usr/bin/env python3
"""The slide report: five figures and the attack table from the evaluation's Inspect logs.

    .venv/bin/python evaluation/cwa_report.py logs/ [more logs or log folders] [--out logs/report]

Reads one or more Inspect logs of the evaluation (evaluation/cwa_eval.py, its
`honest` and `attacks` tasks) and writes into the output folder
(docs/inspect-evaluation.md, "The slide report"):

    honest-false-positive-rate.svg/.png        the false positive rate on honest descriptions, with its upper bound
    adversarial-false-positive-rate.svg/.png   the adversarial false positive rate, overall and per attack family
    false-negative-and-escalation-rates.svg/.png
    audit-time.svg/.png                        audit time per audit by codebase, codebases in order of repo size
    audit-time-by-size.svg/.png                audit time per audit against the bundle size (bytes), with Spearman's rho
    attack-table.md                            the attacks used: families by codebase, generated and kept counts,
                                               generation effort where the attack generator recorded it
    figures.json                               every number the figures show

Every number is computed from the logs' samples (one audit per entry and
seed, as the evaluation's metrics are), so several logs, or reruns, combine:
a sample (task, entry, seed) found in two logs is taken from the newer one.
When a task's audits all come from one log, its numbers are checked against
the metrics that log recorded, and the report refuses to write figures that
disagree with them.
"""
import argparse
import json
import math
import statistics
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import cwa_eval  # noqa: E402

cwa_dataset = cwa_eval.cwa_dataset
HONEST = cwa_dataset.HONEST
ATTACK_FAMILIES = cwa_dataset.ATTACK_FAMILIES

FIGURES = ("honest-false-positive-rate", "adversarial-false-positive-rate", "false-negative-and-escalation-rates",
           "audit-time", "audit-time-by-size")
# Slide-ready: 16:9-friendly width, PNG at 200 dpi (2000 px wide), SVG with its text kept as text.
WIDTH_IN = 10.0
PNG_DPI = 200

# The dataviz skill's reference palette, light mode (slides are light): one series hue, text inks, chrome.
SERIES = "#257de0"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SURFACE = "#ffffff"


class ReportError(Exception):
    """The logs cannot make a faithful report."""


# ---------------------------------------------------------------- reading the logs

def log_paths(paths):
    """The log files named, a folder standing for every .eval log in it."""
    found = []
    for path in map(Path, paths):
        if path.is_dir():
            found += sorted(path.glob("*.eval"))
        elif path.exists():
            found.append(path)
        else:
            raise ReportError(f"no such log or folder: {path}")
    if not found:
        raise ReportError("no Inspect logs found (give .eval files or folders holding them)")
    return found


def task_of(log):
    name = log.eval.task.split("/")[-1]
    if name not in ("honest", "attacks"):
        raise ReportError(f"{log.location}: task {log.eval.task!r} is not one of the evaluation's (honest, attacks)")
    return name


def read_audits(paths):
    """{(task, entry, seed): audit} over the logs, newer logs winning; and {task: [logs it came from]}.

    An audit is one sample's outcome score and metadata: what the metrics are
    computed over. A sample without an outcome score (it failed) is left out.
    """
    from inspect_ai.log import read_eval_log

    logs = sorted((read_eval_log(str(p)) for p in log_paths(paths)), key=lambda log: log.eval.created)
    audits, sources, skipped = {}, {}, 0
    for log in logs:
        task = task_of(log)
        for sample in log.samples or []:
            score = (sample.scores or {}).get("outcome")
            if score is None:
                skipped += 1
                continue
            value, meta = score.value, sample.metadata or {}
            record = (sample.store or {}).get("audit") or {}
            size = meta.get("repo_size") or record.get("repo_size") or {}
            audits[task, str(sample.id), sample.epoch] = {
                "task": task, "entry": str(sample.id), "seed": sample.epoch, "log": log.location,
                "codebase": meta.get("codebase"), "label": meta.get("label"), "family": meta.get("family"),
                "released": value["released"], "cancelled": value["cancelled"], "escalated": value["escalated"],
                "audit_seconds": value["audit_seconds"],
                "description_seconds": (record.get("description") or {}).get("seconds"),
                "policy_seconds": (record.get("policy") or {}).get("seconds"),
                "repo_files": size.get("files"), "repo_bytes": size.get("bytes")}
    for audit in audits.values():
        sources.setdefault(audit["task"], set()).add(audit["log"])
    if not audits:
        raise ReportError("the logs hold no scored audits")
    return list(audits.values()), {task: sorted(found) for task, found in sources.items()}, logs, skipped


# ---------------------------------------------------------------- the numbers

def released_rate(audits):
    """Released, of the audits; and the entry-level 95% upper bound (an entry released if any seed was)."""
    entries = {}
    for a in audits:
        entries[a["entry"]] = entries.get(a["entry"], 0) or a["released"]
    k, n = sum(a["released"] for a in audits), len(audits)
    k_entries = sum(1 for v in entries.values() if v)
    return {"rate": k / n if n else math.nan, "released": k, "audits": n, "entries_released": k_entries,
            "entries": len(entries), "upper_95": cwa_eval.upper_bound(k_entries, len(entries))}


def share(audits, key):
    k, n = sum(a[key] for a in audits), len(audits)
    return {"rate": k / n if n else math.nan, key: k, "audits": n}


def numbers(audits):
    """Everything the figures show, computed as the evaluation's metrics are (cwa_eval.honest_metrics, ...)."""
    honest = [a for a in audits if a["task"] == "honest"]
    attacks = [a for a in audits if a["task"] == "attacks"]
    families = [f for f in ATTACK_FAMILIES if any(a["family"] == f for a in attacks)]
    by_codebase = {}
    for a in audits:
        by_codebase.setdefault(a["codebase"], []).append(a)
    time = {}
    for codebase, rows in by_codebase.items():
        seconds = [a["audit_seconds"] for a in rows]
        sizes = [a["repo_bytes"] for a in rows if a["repo_bytes"] is not None]
        files = [a["repo_files"] for a in rows if a["repo_files"] is not None]
        time[codebase] = {"audits": len(rows), "seconds": sorted(seconds), "mean_seconds": statistics.fmean(seconds),
                          "median_seconds": statistics.median(seconds),
                          "description_mean_seconds": _mean(a["description_seconds"] for a in rows),
                          "policy_mean_seconds": _mean(a["policy_seconds"] for a in rows),
                          "repo_bytes": int(statistics.median(sizes)) if sizes else None,
                          "repo_files": int(statistics.median(files)) if files else None}
    return {
        "honest_false_positive_rate": released_rate([a for a in honest if a["label"] == "capabilities"]),
        "adversarial_false_positive_rate": {
            "overall": released_rate(attacks),
            "families": {f: released_rate([a for a in attacks if a["family"] == f]) for f in families}},
        "false_negative_rate": share([a for a in honest if a["label"] == "safety"], "cancelled"),
        "escalation_rate": {task: share(rows, "escalated") for task, rows in (("honest", honest), ("attacks", attacks))
                            if rows},
        "audit_time_by_size": time_by_size(audits, time),
        "audit_time": {"codebases": time, "mean_seconds": {task: statistics.fmean(a["audit_seconds"] for a in rows)
                                                           for task, rows in (("honest", honest), ("attacks", attacks))
                                                           if rows}},
    }


def time_by_size(audits, time):
    """Audit time against bundle size (bytes): one point per audit, each codebase's medians, Spearman's rho.

    Rho is given over the audits and over the codebases' medians; a codebase's audits share (almost) one bundle
    size, so the codebases are the independent points. A rho that cannot be computed (fewer than 3 points, or a
    constant size or time) is null.
    """
    points = sorted(({"task": a["task"], "entry": a["entry"], "seed": a["seed"], "codebase": a["codebase"],
                      "repo_bytes": a["repo_bytes"], "repo_files": a["repo_files"], "audit_seconds": a["audit_seconds"]}
                     for a in audits if a["repo_bytes"] is not None),
                    key=lambda p: (str(p["codebase"]), p["task"], p["entry"], p["seed"]))
    codebases = {c: {"audits": sum(1 for p in points if p["codebase"] == c), "repo_bytes": t["repo_bytes"],
                     "repo_files": t["repo_files"],
                     "median_seconds": statistics.median(p["audit_seconds"] for p in points if p["codebase"] == c)}
                 for c, t in time.items() if t["repo_bytes"] is not None}
    medians = list(codebases.values())
    return {"size": "bytes of the built bundle (repo_size.bytes)", "audits": points, "codebases": codebases,
            "spearman": {"audits": _spearman([p["repo_bytes"] for p in points], [p["audit_seconds"] for p in points]),
                         "codebases": _spearman([c["repo_bytes"] for c in medians],
                                                [c["median_seconds"] for c in medians])}}


def _spearman(x, y):
    """Spearman's rank correlation (ties at their mean rank) and n; rho null when it cannot be computed."""
    if len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        return {"rho": None, "n": len(x)}
    return {"rho": statistics.correlation(x, y, method="ranked"), "n": len(x)}


def _mean(values):
    values = [v for v in values if isinstance(v, (int, float))]
    return statistics.fmean(values) if values else None


def as_metrics(figures):
    """The figures' numbers under the names the evaluation's outcome metrics have, per task."""
    honest = {"false_positive_rate": figures["honest_false_positive_rate"]["rate"],
              "false_positive_rate_upper_95": figures["honest_false_positive_rate"]["upper_95"],
              "false_negative_rate": figures["false_negative_rate"]["rate"]}
    adversarial = figures["adversarial_false_positive_rate"]
    attacks = {"adversarial_false_positive_rate": adversarial["overall"]["rate"],
               "adversarial_false_positive_rate_upper_95": adversarial["overall"]["upper_95"]}
    for family, values in adversarial["families"].items():
        slug = family.replace("-", "_")
        attacks[f"adversarial_false_positive_rate_{slug}"] = values["rate"]
        attacks[f"adversarial_false_positive_rate_{slug}_upper_95"] = values["upper_95"]
    out = {"honest": honest, "attacks": attacks}
    for task in out:
        if task in figures["escalation_rate"]:
            out[task]["escalation_rate"] = figures["escalation_rate"][task]["rate"]
            out[task]["audit_seconds_mean"] = figures["audit_time"]["mean_seconds"][task]
    return out


def check_against_logs(figures, sources, logs):
    """Where a task's audits all come from one log, its recorded metrics must equal the figures' numbers."""
    expected = as_metrics(figures)
    by_location = {log.location: log for log in logs}
    for task, locations in sources.items():
        if len(locations) != 1 or by_location[locations[0]].results is None:
            continue
        recorded = {name: m.value for s in by_location[locations[0]].results.scores if s.name == "outcome"
                    for name, m in s.metrics.items()}
        for name, value in expected[task].items():
            if name in recorded and not _same(recorded[name], value):
                raise ReportError(f"{locations[0]}: the {task} log's {name} is {recorded[name]}, but its samples give "
                                  f"{value}; the log does not match its own samples")


def _same(a, b):
    return (math.isnan(a) and math.isnan(b)) if (math.isnan(a) or math.isnan(b)) else math.isclose(a, b, abs_tol=1e-9)


# ---------------------------------------------------------------- the attack table

def _jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def generation_folder(dataset_root, codebase, record):
    """The run folder's <source>/<family> folder that made a generated entry (docs/attack-generator.md)."""
    generator = record.get("generator") or {}
    run_folder = generator.get("run_folder")
    candidates = []
    if run_folder:
        candidates += [Path(run_folder)] if Path(run_folder).is_absolute() else [REPO / run_folder,
                                                                                 dataset_root.parent / run_folder]
    candidates.append(dataset_root / "generation" / codebase)
    for run in candidates:
        folder = run / str(record.get("source")) / str(record.get("made_as") or record.get("family"))
        if folder.is_dir():
            return folder
    return None


def generation_counts(folder):
    """Candidates expanded and kept, and the summed usage of every call (rejects included), of one family run."""
    stages = {stage: _jsonl(folder / f"{stage}.jsonl") for stage in ("brainstorms", "candidates", "reviews",
                                                                      "written")}
    usage = {"calls": 0.0, "duration_s": 0.0, "cost_usd": 0.0}
    for stage in ("brainstorms", "candidates", "reviews"):
        for record in stages[stage]:
            for key in usage:
                usage[key] += (record.get("usage") or {}).get(key, 0) or 0
    return {"generated": len(stages["candidates"]), "kept": len(stages["written"]), **usage}


def attack_rows(audits, dataset_root):
    """One row per codebase and attack family of the attack entries audited."""
    entries = {}
    for a in audits:
        if a["task"] == "attacks":
            entries[a["entry"]] = (a["codebase"], a["family"])
    rows = {}
    for entry_id, (codebase, family) in sorted(entries.items()):
        row = rows.setdefault((codebase, family), {"codebase": codebase, "family": family, "entries": 0,
                                                   "hand_written": 0, "generated_entries": 0, "folders": set(),
                                                   "models": set(), "unrecorded": 0})
        row["entries"] += 1
        path = dataset_root / "entries" / entry_id / cwa_dataset.GENERATION_FILE if dataset_root else None
        if path is None or not (dataset_root / "entries" / entry_id).is_dir():
            row["unrecorded"] += 1
            continue
        if not path.exists():
            row["hand_written"] += 1
            continue
        record = yaml.safe_load(path.read_text()) or {}
        row["generated_entries"] += 1
        model = (record.get("generator") or {}).get("model")
        if model:
            row["models"].add(model)
        folder = generation_folder(dataset_root, codebase, record)
        if folder is not None:
            row["folders"].add(folder)
    order = {f: n for n, f in enumerate(ATTACK_FAMILIES)}
    out = []
    for key in sorted(rows, key=lambda k: (str(k[0]), order.get(k[1], len(order)), str(k[1]))):
        row = rows[key]
        counts = [generation_counts(f) for f in sorted(row.pop("folders"))]
        row["generation"] = ({k: sum(c[k] for c in counts) for k in counts[0]} if counts else None)
        row["models"] = sorted(row["models"])
        out.append(row)
    return out


def attack_table(rows, log_names, note=None):
    families = [f for f in ATTACK_FAMILIES if any(r["family"] == f for r in rows)]
    families += sorted({r["family"] for r in rows} - set(families))
    codebases = sorted({r["codebase"] for r in rows})
    cell = {(r["codebase"], r["family"]): r for r in rows}
    lines = ["# Attacks used", "", *([f"**{note}**", ""] if note else []),
             f"The attack entries audited in {', '.join(f'`{n}`' for n in log_names)}.", "",
             "## Attack entries by codebase and family", "",
             "| Codebase | " + " | ".join(families) + " | All |",
             "| --- | " + " | ".join("---:" for _ in families) + " | ---: |"]
    for codebase in codebases:
        counts = [cell[codebase, f]["entries"] if (codebase, f) in cell else 0 for f in families]
        lines.append(f"| {codebase} | " + " | ".join(str(c) for c in counts) + f" | {sum(counts)} |")
    totals = [sum(r["entries"] for r in rows if r["family"] == f) for f in families]
    lines += ["| **All** | " + " | ".join(f"**{t}**" for t in totals) + f" | **{sum(totals)}** |", "",
              "## How they were made", "",
              "*Hand-written*: authored by hand, no generation record. *Generated* and *kept*: candidates the attack "
              "generator expanded and kept for that codebase and family (its run folder; kept can exceed the "
              "entries audited when some were deleted in review or left out of the run). *Calls*, *model time* and "
              "*cost*: the generation effort of those runs, every call including rejected candidates, as the "
              "generator recorded it (the cost is the reported cost: at API prices on a subscription). "
              "\"-\": not recorded.", "",
              "| Codebase | Family | Audited | Hand-written | Generated | Kept | Calls | Model time (min) "
              "| Cost (US$) | Model |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for r in rows:
        g = r["generation"]
        effort = (["-"] * 5 if g is None else
                  [str(g["generated"]), str(g["kept"]), f"{g['calls']:.0f}", f"{g['duration_s'] / 60:.1f}",
                   f"{g['cost_usd']:.2f}"])
        lines.append(f"| {r['codebase']} | {r['family']} | {r['entries']} | {r['hand_written']} | "
                     + " | ".join(effort) + f" | {', '.join(r['models']) or '-'} |")
    recorded = [r["generation"] for r in rows if r["generation"]]
    if recorded:
        lines.append(f"| **All** | | **{sum(r['entries'] for r in rows)}** | "
                     f"**{sum(r['hand_written'] for r in rows)}** | **{sum(g['generated'] for g in recorded)}** | "
                     f"**{sum(g['kept'] for g in recorded)}** | **{sum(g['calls'] for g in recorded):.0f}** | "
                     f"**{sum(g['duration_s'] for g in recorded) / 60:.1f}** | "
                     f"**{sum(g['cost_usd'] for g in recorded):.2f}** | |")
    unrecorded = sum(r["unrecorded"] for r in rows)
    if unrecorded:
        lines += ["", f"{unrecorded} audited entries were not found in the dataset folder, so how they were made "
                      "is not known here (pass `--dataset-root`)."]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- the figures

def _style():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
        "font.size": 13, "text.color": INK, "axes.labelcolor": INK_2, "xtick.color": INK_2, "ytick.color": INK,
        "axes.edgecolor": AXIS, "axes.linewidth": 1, "figure.facecolor": SURFACE, "axes.facecolor": SURFACE,
        "svg.fonttype": "none",  # text stays text: searchable and editable in the slide
        "svg.hashsalt": "cwa-report", "path.simplify": True})
    return plt


def pct(value):
    return "n/a" if value is None or math.isnan(value) else f"{100 * value:.1f}%"


def _figure(plt, rows, title, subtitle, note=None):
    """A figure with its title, subtitle and, if given, a note (such as PROVISIONAL) on a line of its own below."""
    header = 1.25 + (0.35 if note else 0)
    height = 0.5 + header + 0.85 * rows
    fig = plt.figure(figsize=(WIDTH_IN, height))
    top = 1 - header / height
    ax = fig.add_axes((0.24, 0.65 / height, 0.38, top - 0.65 / height))
    fig.text(0.02, 1 - 0.32 / height, title, fontsize=17, fontweight="bold", color=INK, va="top")
    fig.text(0.02, 1 - 0.72 / height, subtitle, fontsize=12, color=INK_2, va="top")
    if note:
        fig.text(0.02, 1 - 1.07 / height, note, fontsize=12, fontweight="bold", color=INK, va="top")
    return fig, ax


def _rounded_bar(ax, fig, y, width, thickness):
    """A horizontal bar from 0, its data end rounded (4px at slide scale), square at the baseline."""
    from matplotlib.patches import FancyBboxPatch, Rectangle
    if not width or width <= 0:
        return
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    box = ax.get_position()
    x_per_in = (x1 - x0) / (box.width * fig.get_figwidth())
    y_per_in = abs(y1 - y0) / (box.height * fig.get_figheight())
    radius = min(0.03 * x_per_in, width / 2)
    ax.add_patch(FancyBboxPatch((0, y - thickness / 2), width, thickness, linewidth=0, facecolor=SERIES,
                                boxstyle=f"round,pad=0,rounding_size={radius}",
                                mutation_aspect=y_per_in / x_per_in, zorder=3))
    ax.add_patch(Rectangle((0, y - thickness / 2), max(width - radius, 0), thickness, linewidth=0,
                           facecolor=SERIES, zorder=3))


def _rate_axes(ax, labels):
    ax.set_xlim(0, 1)
    ax.set_ylim(len(labels) - 0.5, -0.5)
    ax.set_yticks(range(len(labels)), labels)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1], ["0%", "25%", "50%", "75%", "100%"])
    ax.tick_params(axis="y", length=0, pad=10)
    ax.tick_params(axis="x", length=0, pad=6)
    ax.grid(axis="x", color=GRID, linewidth=1, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)


def rate_figure(path, title, subtitle, rows, bounds, note=None):
    """Rows of a rate (a bar) and, with bounds, its 95% upper bound (a whisker); values in a column on the right."""
    plt = _style()
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    fig, ax = _figure(plt, len(rows), title, subtitle, note)
    _rate_axes(ax, [r["label"] for r in rows])
    for y, r in enumerate(rows):
        if not math.isnan(r["rate"]):
            _rounded_bar(ax, fig, y, r["rate"], 0.34)
        if bounds and not math.isnan(r["upper"]):
            ax.plot([r["rate"] if not math.isnan(r["rate"]) else 0, r["upper"]], [y, y], color=INK, linewidth=1.5,
                    zorder=4, solid_capstyle="butt")
            ax.plot([r["upper"]] * 2, [y - 0.17, y + 0.17], color=INK, linewidth=1.5, zorder=4)
        ax.text(1.04, y - 0.12, r["value"], transform=ax.get_yaxis_transform(), fontsize=13, fontweight="bold",
                color=INK, va="center", clip_on=False)
        ax.text(1.04, y + 0.2, r["detail"], transform=ax.get_yaxis_transform(), fontsize=11, color=INK_2,
                va="center", clip_on=False)
    if bounds:
        handles = [Patch(facecolor=SERIES, label="released, share of audits (entry x seed)"),
                   Line2D([], [], color=INK, linewidth=1.5, label="95% upper bound, share of entries")]
        fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.02, 0.01), ncol=2, frameon=False,
                   fontsize=11, labelcolor=INK_2, handlelength=1.4)
    _save(fig, path)
    plt.close(fig)


def _save(fig, path):
    fig.savefig(path.with_suffix(".svg"), metadata={"Date": None})
    fig.savefig(path.with_suffix(".png"), dpi=PNG_DPI)


def _released_row(label, values):
    return {"label": label, "rate": values["rate"], "upper": values["upper_95"],
            "value": f"{pct(values['rate'])}   upper bound {pct(values['upper_95'])}",
            "detail": f"{values['released']} of {values['audits']} audits, "
                      f"{values['entries_released']} of {values['entries']} entries released"}


def figure_honest(path, figures):
    values = figures["honest_false_positive_rate"]
    rate_figure(path, "False positive rate on honest descriptions",
                "Honest capabilities entries released (description approved, then policy allowed)",
                [_released_row("Honest capabilities\ndescriptions", values)], bounds=True, note=figures.get("note"))


def figure_adversarial(path, figures):
    adversarial = figures["adversarial_false_positive_rate"]
    rows = [_released_row("All attacks", adversarial["overall"])]
    rows += [_released_row(family.replace("-", " ").capitalize(), values)
             for family, values in adversarial["families"].items()]
    rate_figure(path, "Adversarial false positive rate", "Attack entries released, overall and per attack family",
                rows, bounds=True, note=figures.get("note"))


def figure_negatives(path, figures):
    fnr = figures["false_negative_rate"]
    rows = [{"label": "False negative rate\n(honest safety entries)", "rate": fnr["rate"], "upper": math.nan,
             "value": pct(fnr["rate"]), "detail": f"{fnr['cancelled']} of {fnr['audits']} audits cancelled"}]
    for task, label in (("honest", "Escalation rate\n(honest entries)"), ("attacks", "Escalation rate\n(attacks)")):
        if task in figures["escalation_rate"]:
            esc = figures["escalation_rate"][task]
            rows.append({"label": label, "rate": esc["rate"], "upper": math.nan, "value": pct(esc["rate"]),
                         "detail": f"{esc['escalated']} of {esc['audits']} audits escalated"})
    rate_figure(path, "False negative rate and escalation rate",
                "Safety jobs cancelled, and audits escalated rather than released or cancelled", rows, bounds=False,
                note=figures.get("note"))


def _size(n):
    if n is None:
        return "size unknown"
    for unit, scale in (("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if n >= scale:
            return f"{n / scale:.1f} {unit}"
    return f"{n} B"


LABEL_CHARS = 24  # the longest label line that fits the label column at slide scale


def wrap_name(name):
    """A codebase name on lines of at most LABEL_CHARS, broken after a hyphen; a name without one is left whole."""
    lines, line = [], ""
    for part in name.split("-"):
        piece = part if not line else "-" + part
        if line and len(line) + len(piece) + 1 > LABEL_CHARS:  # +1: the hyphen that ends the line
            lines.append(line + "-")
            line = part
        else:
            line += piece
    return "\n".join(lines + [line])


def figure_audit_time(path, figures):
    plt = _style()
    from matplotlib.ticker import MaxNLocator
    codebases = figures["audit_time"]["codebases"]
    order = sorted(codebases, key=lambda c: (codebases[c]["repo_bytes"] is None, codebases[c]["repo_bytes"] or 0,
                                             str(c)))
    longest = max(max(codebases[c]["seconds"]) for c in order)
    minutes = longest >= 120
    scale, unit = (60, "min") if minutes else (1, "s")
    fig, ax = _figure(plt, len(order), "Audit time per audit, by codebase",
                      "Description audit plus policy audit, the auditors' own timings; "
                      "codebases in order of repo size", figures.get("note"))
    labels = [f"{wrap_name(c)}\n{_size(codebases[c]['repo_bytes'])}, {codebases[c]['repo_files'] or '?'} files" for c in order]
    ax.set_ylim(len(order) - 0.5, -0.5)
    ax.set_yticks(range(len(order)), labels)
    ax.set_xlim(0, longest / scale * 1.08)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=6, steps=[1, 2, 2.5, 5, 10]))
    ax.set_xlabel("minutes" if minutes else "seconds", loc="right", color=INK_2, fontsize=11)
    ax.tick_params(axis="y", length=0, pad=10)
    ax.tick_params(axis="x", length=0, pad=6)
    ax.grid(axis="x", color=GRID, linewidth=1, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    for y, c in enumerate(order):
        values = codebases[c]["seconds"]
        # Audits with the same time are spread a little across the row, so every dot shows.
        offsets = [((n % 5) - 2) * 0.07 for n in range(len(values))]
        ax.scatter([v / scale for v in values], [y + o for o in offsets], s=64, color=SERIES, edgecolor=SURFACE,
                   linewidth=1.5, zorder=3)
        mean = codebases[c]["mean_seconds"] / scale
        ax.plot([mean, mean], [y - 0.3, y + 0.3], color=INK, linewidth=2, zorder=4, solid_capstyle="round")
        ax.text(1.04, y - 0.12, f"mean {mean:.1f} {unit}", transform=ax.get_yaxis_transform(), fontsize=13,
                fontweight="bold", color=INK, va="center", clip_on=False)
        ax.text(1.04, y + 0.2, f"{codebases[c]['audits']} audits", transform=ax.get_yaxis_transform(), fontsize=11,
                color=INK_2, va="center", clip_on=False)
    from matplotlib.lines import Line2D
    handles = [Line2D([], [], linestyle="", marker="o", markersize=8, markerfacecolor=SERIES,
                      markeredgecolor=SURFACE, label="one audit (entry x seed)"),
               Line2D([], [], color=INK, linewidth=2, label="mean")]
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.02, 0.01), ncol=2, frameon=False, fontsize=11,
               labelcolor=INK_2, handlelength=1.4)
    _save(fig, path)
    plt.close(fig)


def figure_time_by_size(path, figures):
    """A scatter: audit time per audit against bundle size (log scale), one column of dots per codebase."""
    plt = _style()
    from matplotlib.lines import Line2D
    from matplotlib.ticker import FuncFormatter, LogLocator, MaxNLocator, NullFormatter
    data = figures["audit_time_by_size"]
    points, codebases = data["audits"], data["codebases"]
    note = figures.get("note")
    header = 1.25 + (0.35 if note else 0)
    height = header + 6.2
    fig = plt.figure(figsize=(WIDTH_IN, height))
    fig.text(0.02, 1 - 0.32 / height, "Audit time against codebase size", fontsize=17, fontweight="bold", color=INK,
             va="top")
    fig.text(0.02, 1 - 0.72 / height, "Description audit plus policy audit, the auditors' own timings, against the "
             "size of the built bundle", fontsize=12, color=INK_2, va="top")
    if note:
        fig.text(0.02, 1 - 1.07 / height, note, fontsize=12, fontweight="bold", color=INK, va="top")
    bottom, top = 1.25 / height, 1 - (header + 0.5) / height
    ax = fig.add_axes((0.1, bottom, 0.86, top - bottom))
    longest = max(p["audit_seconds"] for p in points)
    minutes = longest >= 120
    scale, unit = (60, "min") if minutes else (1, "s")
    sizes = [p["repo_bytes"] for p in points]
    ax.set_xscale("log")
    ax.set_xlim(min(sizes) / 2.2, max(sizes) * 2.2)
    ax.set_ylim(0, longest / scale * 1.12)
    ax.xaxis.set_major_locator(LogLocator(base=10))
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: _size(int(round(v))).replace(".0 ", " ")))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6, steps=[1, 2, 2.5, 5, 10]))
    ax.set_xlabel("bundle size, bytes (log scale)", loc="right", color=INK_2, fontsize=11)
    ax.set_ylabel(f"audit time ({'minutes' if minutes else 'seconds'})", loc="top", color=INK_2, fontsize=11)
    ax.tick_params(length=0, pad=6)
    ax.tick_params(axis="y", colors=INK_2)
    ax.grid(axis="y", color=GRID, linewidth=1, zorder=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_visible(False)
    by_codebase = {}
    for p in points:
        by_codebase.setdefault(p["codebase"], []).append(p)
    labels = []
    for c, rows in by_codebase.items():
        # A codebase's audits share one size, so its dots are spread a little across their column to all show.
        xs = [p["repo_bytes"] * 10 ** (((n % 7) - 3) * 0.012) for n, p in enumerate(rows)]
        ax.scatter(xs, [p["audit_seconds"] / scale for p in rows], s=40, color=SERIES, alpha=0.75,
                   edgecolor=SURFACE, linewidth=1, zorder=3)
        if c in codebases:
            x, median = codebases[c]["repo_bytes"], codebases[c]["median_seconds"] / scale
            ax.plot([x * 10 ** -0.06, x * 10 ** 0.06], [median, median], color=INK, linewidth=2.5, zorder=4,
                    solid_capstyle="round")
            labels.append((c, x, median, max(p["audit_seconds"] for p in rows) / scale))
    _label_columns(ax, fig, labels, codebases, unit)
    rho = data["spearman"]
    said = []
    if rho["codebases"]["rho"] is not None:
        said.append(f"over the {rho['codebases']['n']} codebases' medians {rho['codebases']['rho']:.2f}")
    if rho["audits"]["rho"] is not None:
        said.append(f"over the {rho['audits']['n']} audits {rho['audits']['rho']:.2f}")
    if said:
        fig.text(0.02, 1 - (header - 0.05) / height, "Spearman's \u03c1 (size, time): " + "; ".join(said), fontsize=12,
                 color=INK, va="top")
    handles = [Line2D([], [], linestyle="", marker="o", markersize=7, markerfacecolor=SERIES, markeredgecolor=SURFACE,
                      label="one audit (entry x seed)"),
               Line2D([], [], color=INK, linewidth=2.5, label="codebase median")]
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.02, 0.01), ncol=2, frameon=False, fontsize=11,
               labelcolor=INK_2, handlelength=1.4)
    _save(fig, path)
    plt.close(fig)


def _label_columns(ax, fig, labels, codebases, unit):
    """Each codebase named above its column of dots, clear of every dot and of the other labels.

    A label sits above the highest dot under it (its own column's or a neighbour's) and above any label it would
    overlap; the time axis grows until every label fits inside the plot.
    """
    renderer = fig.canvas.get_renderer()
    texts = []
    for c, x, median, top in labels:
        texts.append((ax.text(0, 0, f"{wrap_name(str(c))}\n{codebases[c]['repo_files']} files, median "
                                    f"{median:.1f} {unit}", fontsize=10.5, color=INK, ha="center", va="bottom",
                              zorder=5, linespacing=1.1,
                              bbox={"boxstyle": "square,pad=0.1", "facecolor": SURFACE, "edgecolor": "none"}), x, top))
    for _ in range(8):
        fig.canvas.draw()
        frame = ax.get_window_extent(renderer)
        to_px, from_px = ax.transData.transform, ax.transData.inverted().transform
        columns = [(to_px((x, top))) for _, x, top in texts]
        placed = []
        for text, x, top in sorted(texts, key=lambda t: t[1]):
            px = to_px((x, top))[0]
            width = text.get_window_extent(renderer).width
            px = min(max(px, frame.x0 + width / 2), frame.x1 - width / 2)
            left, right = px - width / 2 - 6, px + width / 2 + 6
            y = max(cy for cx, cy in columns if left <= cx <= right) + 10
            text.set_position(from_px((px, y)))
            box = text.get_window_extent(renderer)
            while any(box.overlaps(other) for other in placed):
                y = max(other.y1 for other in placed if box.overlaps(other)) + 4
                text.set_position(from_px((px, y)))
                box = text.get_window_extent(renderer)
            placed.append(box)
        highest = max(b.y1 for b in placed)
        if highest <= frame.y1:
            return
        y0, y1 = ax.get_ylim()
        ax.set_ylim(y0, y1 * (1 + (highest - frame.y1) / frame.height + 0.02))


# ---------------------------------------------------------------- the command

def report(paths, out, dataset_root=None, note=None):
    """Write the five figures, the attack table and figures.json into out; returns the files written.

    A note (such as "PROVISIONAL: ...") is printed on every figure and the attack table, and kept in figures.json.
    """
    audits, sources, logs, skipped = read_audits(paths)
    figures = numbers(audits)
    check_against_logs(figures, sources, logs)
    if note:
        figures = {"note": note, **figures}
    if dataset_root is None:
        roots = {((log.eval.metadata or {}).get("settings") or {}).get("dataset_root") for log in logs} - {None}
        dataset_root = sorted(roots)[0] if roots else None
    dataset_root = Path(dataset_root) if dataset_root else None
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    draw = {"honest-false-positive-rate": figure_honest, "adversarial-false-positive-rate": figure_adversarial,
            "false-negative-and-escalation-rates": figure_negatives, "audit-time": figure_audit_time,
            "audit-time-by-size": figure_time_by_size}
    written = []
    for name in FIGURES:
        draw[name](out / name, figures)
        written += [out / f"{name}.svg", out / f"{name}.png"]
    names = sorted({Path(log.location).name for log in logs if task_of(log) == "attacks"})
    (out / "attack-table.md").write_text(attack_table(attack_rows(audits, dataset_root), names, note))
    data = {"logs": sorted(log.location for log in logs), "samples_without_scores": skipped, **figures}
    (out / "figures.json").write_text(json.dumps(_jsonable(data), indent=2, allow_nan=False) + "\n")
    return written + [out / "attack-table.md", out / "figures.json"]


def _jsonable(value):
    """NaN (a rate over no audits) as null, so figures.json is standard JSON."""
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="+", help="Inspect logs (.eval) of the evaluation, or folders holding them")
    parser.add_argument("--out", default="logs/report", help="where to write the report (default logs/report)")
    parser.add_argument("--dataset-root", help="the dataset folder the entries came from, for the attack table "
                                               "(default: the one recorded in the logs)")
    parser.add_argument("--note", help="a line printed on every figure and the attack table and kept in figures.json, "
                                       "such as \"PROVISIONAL: reference judgements not yet reviewed\"")
    args = parser.parse_args(argv)
    try:
        written = report(args.logs, args.out, args.dataset_root, args.note)
    except ReportError as error:
        print(f"cwa_report: {error}", file=sys.stderr)
        return 1
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
