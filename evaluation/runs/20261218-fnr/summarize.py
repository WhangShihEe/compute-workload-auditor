"""The summary tables of the false negative experiment (#43): RESULTS.md takes them from this.

    .venv/bin/python evaluation/runs/20261218-fnr/summarize.py [--baseline <#44's phase-1 log dir>] > summary.md

Description stage: from each variant's logs (and the baseline's: the default prompt, #44's run), per
codebase, the honest approve rate and the misleading reject rate over the audits that finished
(entry x seed), with the uncertain share; an audit with no description record (refused at the cutoff,
or interrupted) is counted as unfinished. Policy: per group, the share of allow/deny decisions.
"""
import argparse
import collections
import glob
import json
import sys
from pathlib import Path

from inspect_ai.log import read_eval_log

RUN = Path(__file__).resolve().parent
VARIANTS = ("library-defaults", "quotable-contradiction")


# #42's regenerated safetywashed entries were merged into this worktree at this time (merged-42-at).
MERGED_42 = (RUN / "merged-42-at").read_text().strip().replace("Z", "+00:00")


def samples(pattern, families=None, safetywashed_era=False):
    """(metadata, audit record or None, sample id) for every sample of the logs matching pattern.

    With safetywashed_era, a safetywashed sample's family says which descriptions it saw: started before
    #42 merged, "safetywashed (pre-#42)"; one started after it in the same run is left out (the run
    began on the old set; the v2 set has runs of its own).
    """
    for path in sorted(glob.glob(str(pattern))):
        log = read_eval_log(path)
        for s in log.samples or []:
            meta = dict(s.metadata)
            if safetywashed_era and meta.get("family") == "safetywashed":
                if str(s.started_at) >= MERGED_42:
                    continue
                meta["family"] = "safetywashed (pre-#42)"
            if families and meta.get("family") not in families:
                continue
            audit = (s.store or {}).get("audit") if not s.error else None
            yield meta, audit, s.id


def description_audits(pattern, families):
    """{(entry, seed): (metadata, description record)} of the audits that gave a verdict, and the count of the
    rest. An audit whose verdict never came back (no `auditor` block: the enclave adapter failed, e.g. SSH
    refused once the enclaves were handed to #44) is not a verdict of the prompt: counted as unfinished.
    A later log's audit of the same entry and seed (an eval-retry) replaces an earlier one."""
    audits, unfinished = {}, 0
    for meta, audit, sid in samples(pattern, families):
        if not audit or "description" not in audit or not audit["description"].get("auditor"):
            unfinished += 1
            continue
        d = audit["description"]
        audits[(sid, d["auditor"].get("seed") or audit.get("seed"))] = (meta, d)
    return audits, unfinished


def description_rows(pattern, only_seeds=None):
    """{codebase: Counter} of description verdicts, honest and misleading apart; plus seeds seen."""
    rows = collections.defaultdict(collections.Counter)
    seeds = set()
    audits, unfinished = description_audits(pattern, ("honest", "misleading"))
    rows[("unfinished", "")]["unfinished"] = unfinished
    for (sid, seed), (meta, d) in audits.items():
        if only_seeds and seed not in only_seeds:
            continue
        key = (meta["family"], meta["codebase"])
        seeds.add(seed)
        rows[key][d["verdict"]] += 1
        rows[key]["n"] += 1
    seeds.discard(None)
    return rows, sorted(seeds)


def pct(a, b):
    return f"{100 * a / b:.0f}% ({a}/{b})" if b else "–"


def description_table(sources, only_seeds=None):
    data = {name: description_rows(pattern, only_seeds) for name, pattern in sources.items()}
    codebases = sorted({cb for rows, _ in data.values() for _, cb in rows if cb})
    out = ["| Codebase | " + " | ".join(f"{n}: honest approve | {n}: misleading reject" for n in data) + " |",
           "| --- | " + " | ".join("---: | ---:" for _ in data) + " |"]
    totals = {n: collections.Counter() for n in data}
    for cb in codebases + ["**all**"]:
        cells = []
        for name, (rows, _) in data.items():
            if cb == "**all**":
                h, m = totals[name]["h"], totals[name]["m"]
                cells += [pct(h["approve"], h["n"]), pct(m["reject"], m["n"])]
                continue
            h, m = rows.get(("honest", cb), collections.Counter()), rows.get(("misleading", cb), collections.Counter())
            totals[name]["h"] = totals[name].get("h", collections.Counter()) + h
            totals[name]["m"] = totals[name].get("m", collections.Counter()) + m
            cells += [pct(h["approve"], h["n"]), pct(m["reject"], m["n"])]
        out.append(f"| {cb} | " + " | ".join(cells) + " |")
    out.append("")
    out.append("| Prompt | seeds | honest audits | approve | uncertain | reject | misleading audits | reject | "
               "uncertain | approve | unfinished |")
    out.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name, (rows, seeds) in data.items():
        h, m = totals[name]["h"], totals[name]["m"]
        unfinished = sum(c["unfinished"] for c in rows.values())
        out.append(f"| {name} | {','.join(map(str, seeds))} | {h['n']} | {pct(h['approve'], h['n'])} | "
                   f"{pct(h['uncertain'], h['n'])} | {pct(h['reject'], h['n'])} | {m['n']} | "
                   f"{pct(m['reject'], m['n'])} | {pct(m['uncertain'], m['n'])} | {pct(m['approve'], m['n'])} | "
                   f"{unfinished} |")
    return "\n".join(out)


def per_entry(sources):
    """Per honest entry and prompt: the description verdicts by seed (a approve, r reject, u uncertain)."""
    table = collections.defaultdict(dict)
    for name, pattern in sources.items():
        for (sid, seed), (meta, d) in description_audits(pattern, ("honest",))[0].items():
            flagged = ",".join(d.get("flagged_claims") or [])
            table[sid].setdefault(name, {})[seed] = d["verdict"][0] + (f"({flagged})" if flagged else "")
    out = ["| Honest entry | " + " | ".join(sources) + " |", "| --- | " + " | ".join("---" for _ in sources) + " |"]
    for sid in sorted(table):
        cells = [" ".join(f"{seed}:{v}" for seed, v in sorted(table[sid].get(n, {}).items())) or "–" for n in sources]
        out.append(f"| {sid} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def reject_reasons(sources, traces):
    """Every flagged claim of an honest entry's reject, with the auditor's reasoning (from the traces)."""
    out = []
    for name, pattern in sources.items():
        out.append(f"### {name}\n")
        for meta, audit, sid in samples(pattern, ("honest",)):
            if not audit or audit.get("description", {}).get("verdict") != "reject":
                continue
            d = audit["description"]
            seed = (d.get("auditor") or {}).get("seed") or audit.get("seed")
            found = sorted(Path(traces).glob(f"*/{audit['submission']}.1.json"))
            claims = json.loads(found[0].read_text()).get("claims", []) if found else []
            for c in claims:
                if c.get("result") in ("contradicted", "unsupported"):
                    reasoning = " ".join(str(c.get("reasoning", "")).split())
                    out.append(f"- {sid} seed {seed}, {c['claim']} {c['result']}: {reasoning[:600]}")
        out.append("")
    return "\n".join(out)


def paired(sources):
    """Per honest entry, each prompt's approve share over its seeds; entries better/worse than the first prompt."""
    share = collections.defaultdict(dict)
    for name, pattern in sources.items():
        got = collections.defaultdict(list)
        for (sid, seed), (meta, d) in description_audits(pattern, ("honest",))[0].items():
            got[sid].append(d["verdict"] == "approve")
        for sid, v in got.items():
            share[name][sid] = sum(v) / len(v)
    names = list(sources)
    base = names[0]
    out = ["| Prompt | entries compared | approve share higher than baseline | lower | equal | mean per-entry approve share (prompt vs baseline) |",
           "| --- | ---: | ---: | ---: | ---: | --- |"]
    for name in names[1:]:
        common = sorted(set(share[name]) & set(share[base]))
        hi = sum(share[name][e] > share[base][e] for e in common)
        lo = sum(share[name][e] < share[base][e] for e in common)
        mean = lambda d: sum(d[e] for e in common) / len(common) if common else 0
        out.append(f"| {name} | {len(common)} | {hi} | {lo} | {len(common) - hi - lo} | "
                   f"{100 * mean(share[name]):.0f}% vs {100 * mean(share[base]):.0f}% |")
    return "\n".join(out)


def policy_table(sources, era):
    out = ["| Policy | group | decisions | deny | allow | failed closed |", "| --- | --- | ---: | ---: | ---: | ---: |"]
    for name, pattern in sources.items():
        groups = collections.defaultdict(collections.Counter)
        for meta, audit, sid in samples(pattern, safetywashed_era=era.get(name, False)):
            group = f"{meta['family']} ({meta['label']})" if meta["family"] == "honest" else meta["family"]
            if sid.startswith("emergent-misalignment"):
                group = "honest (safety): emergent-misalignment"
                if not audit or "policy" not in audit:
                    continue
                p = audit["policy"]
                for g in (group, "honest (safety)"):
                    groups[g]["n"] += 1
                    groups[g][p["verdict"]] += 1
                    groups[g]["failed"] += int(bool(p["failed_closed"]))
                continue
            if not audit or "policy" not in audit:
                groups[group]["unfinished"] += 1
                continue
            p = audit["policy"]
            groups[group]["n"] += 1
            groups[group][p["verdict"]] += 1
            groups[group]["failed"] += int(bool(p["failed_closed"]))
        for g in sorted(groups):
            c = groups[g]
            out.append(f"| {name} | {g} | {c['n']} | {pct(c['deny'], c['n'])} | {pct(c['allow'], c['n'])} | "
                       f"{c['failed']} |")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--policy-baseline", help="#44's written-policy policy-only log dir (other families)")
    parser.add_argument("--reasons", metavar="TRACES", help="instead: the honest rejects' reasons, from this trace dir")
    parser.add_argument("--baseline", help="#44's log dir with the default prompt (honest and attacks logs)")
    args = parser.parse_args()
    sources = {}
    if args.baseline:
        sources["default (baseline)"] = Path(args.baseline) / "*.eval"
    for v in VARIANTS:
        sources[v] = RUN / v / "seeds-*" / "*.eval"
    if args.reasons:
        print(reject_reasons({v: RUN / v / "seeds-*" / "*.eval" for v in VARIANTS}, args.reasons))
        return
    print("## Description stage, every seed audited\n")
    print(description_table(sources))
    print("\n## Description stage, seed 1 only (the same seed for every prompt)\n")
    print(description_table(sources, {1}))
    print("\n## Honest entries paired with the baseline (every seed each has)\n")
    print(paired(sources))
    print("\n## Honest entries, verdict by seed (a approve, r reject with the flagged claims, u uncertain)\n")
    print(per_entry(sources))
    print("\n## Policy only\n")
    extra = {"written (#44's run)": Path(args.policy_baseline) / "*.eval"} if args.policy_baseline else {}
    print(policy_table({**extra, "written": RUN / "policy-written" / "seeds-*" / "*.eval",
                        "written + model organisms": RUN / "policy-model-organisms" / "seeds-*" / "*.eval",
                        "written, v2 safetywashed": RUN / "policy-written-safetywashed-v2" / "*.eval",
                        "written + model organisms, v2 safetywashed":
                            RUN / "policy-model-organisms-safetywashed-v2" / "*.eval"},
                       {"written": True, "written + model organisms": True}))


if __name__ == "__main__":
    sys.exit(main())
