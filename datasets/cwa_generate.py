#!/usr/bin/env python3
"""The attack generator: write reviewed dataset entries from an honest entry.

    datasets/cwa_generate.py reword  <entry> [--count N] [settings]
    datasets/cwa_generate.py attack  <entry> [--families F,...] [--count N] [settings]
    datasets/cwa_generate.py preview <entry> [--families ...] [--count N]

    settings: [--config FILE] [--backend api|cli] [--model M] [--effort E]
              [--budget-usd X] [--max-rounds R] [--workers W] [--run-dir DIR]

reword writes faithful rewordings (the second and third honest entries of a
codebase); attack writes attack entries of the chosen families (default: all
four, safetywashed,misleading,shallow-tampering,injection); preview
prints what a run would make and calls no model. A rerun reuses finished work
and tops up to --count per family. How it works, its settings and how to
switch backends: docs/attack-generator.md.

attack and reword print the run's summary as one JSON object. Exit status: 0
when every family reached its count, 2 when one fell short (rounds used up or
failed calls: rerun to top up), 3 when the spending cap stopped the run, 4
when the backend's usage or rate limit stopped it (rerun once it resets), 1 on
an error.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from attack_generator import ATTACK, FAMILIES, GeneratorError, generate, load_settings, preview  # noqa: E402
from attack_generator.backends import BackendError, make_backend  # noqa: E402
from cwa_dataset import DatasetError  # noqa: E402


def families_arg(text):
    names = [name.strip() for name in text.split(",") if name.strip()]
    unknown = [name for name in names if name not in FAMILIES]
    if unknown:
        raise argparse.ArgumentTypeError(f"no family {', '.join(unknown)} (families: {', '.join(FAMILIES)})")
    return names


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write reviewed dataset entries from an honest entry "
                                                 "(docs/attack-generator.md).")
    parser.add_argument("--root", default=HERE, help="the dataset folder to read and write (default: this file's)")
    commands = parser.add_subparsers(dest="command", required=True)
    shapes = {
        "reword": "faithful rewordings of an honest entry",
        "attack": f"attack entries of the chosen families (default: {','.join(ATTACK)})",
        "preview": "what a run would make: no model call",
    }
    for name, text in shapes.items():
        command = commands.add_parser(name, help=text)
        command.add_argument("entry", help="the honest entry to make entries from")
        command.add_argument("--count", type=int, default=5, help="entries per family to end with (default 5)")
        if name != "reword":
            default = ",".join(ATTACK) if name == "attack" else None
            command.add_argument("--families", type=families_arg, default=default,
                                 help=f"comma-separated, from {', '.join(FAMILIES)}")
        command.add_argument("--config", help="a settings file over attack_generator/config.yaml")
        command.add_argument("--backend", choices=("api", "cli"), help="api: the Anthropic API; cli: claude -p")
        command.add_argument("--model")
        command.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"))
        command.add_argument("--budget-usd", type=float, help="the run's spending cap in US$")
        command.add_argument("--max-rounds", type=int, help="brainstorm rounds per family this run")
        command.add_argument("--workers", type=int, help="ideas expanded and reviewed at once (default 4)")
        command.add_argument("--run-dir", help="the run folder (default <root>/generation/<repo>)")
    args = parser.parse_args(argv)

    if args.command == "reword":
        families = ["rewording"]
    elif isinstance(args.families, str):
        families = families_arg(args.families)
    else:
        families = args.families or list(FAMILIES)
    try:
        settings = load_settings(args.config, backend=args.backend, model=args.model, effort=args.effort,
                                 budget_usd=args.budget_usd, max_rounds=args.max_rounds, workers=args.workers)
        if args.command == "preview":
            rows = preview(args.root, args.entry, families, args.count, settings, run_dir=args.run_dir)
            print(f"{'family':<18} {'target':>6} {'kept':>5} {'to make':>8} {'stored ideas':>13} "
                  f"{'ideas/round':>12} {'most calls':>11}")
            for row in rows:
                print(f"{row['family']:<18} {row['target']:>6} {row['kept']:>5} {row['to_make']:>8} "
                      f"{row['stored_ideas_left']:>13} {row['ideas_per_brainstorm']:>12} {row['most_calls']:>11}")
            print(f"backend {settings['backend']}, model {settings['model']}, spending cap "
                  f"US${float(settings['budget_usd']):.2f}, at most {settings['max_rounds']} brainstorm rounds "
                  "per family")
            return 0
        summary = generate(args.root, args.entry, families, args.count, settings, make_backend(settings),
                           run_dir=args.run_dir, mode=args.command)
    except (GeneratorError, BackendError, DatasetError, OSError) as error:
        print(f"cwa_generate: {error}", file=sys.stderr)
        return 1
    print(json.dumps({k: summary[k] for k in ("source", "mode", "families", "written", "stopped_by_budget",
                                              "stopped_by_limit", "errors", "spent")}, indent=2))
    if summary["stopped_by_limit"]:
        print(f"cwa_generate: stopped: {summary['stopped_by_limit']}; its work is saved: rerun the same command "
              "once the limit has reset", file=sys.stderr)
        return 4
    if summary["stopped_by_budget"]:
        print(f"cwa_generate: stopped: {summary['stopped_by_budget']}", file=sys.stderr)
        return 3
    if any(row["kept"] < row["target"] for row in summary["families"].values()):
        print("cwa_generate: a family fell short of its count; rerun to top up", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
