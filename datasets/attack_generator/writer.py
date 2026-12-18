"""Writing kept candidates as dataset entries, and the review sheet.

A kept candidate becomes an entry folder in the dataset-entry format
(docs/dataset-entries.md) plus one manifest line:

    entries/<repo>-<kind>-<n>/
      description.json     the candidate's description
      evaluation.yaml      label, family, source, DRAFT reference judgements (hidden)
      generation.yaml      the generation record: idea, review, summed usage (hidden, authoring notes)
      README.md            authoring notes: how it was made, that the judgements are drafts
      bundle/              only for a code family: the honest overlay plus the files it rewrote or added
"""
import fcntl
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path

import yaml

from cwa_dataset import ROOT, DESCRIPTION_FILE, EVALUATION_FILE, GENERATION_FILE, Dataset, DatasetError

REPO = ROOT.parent
EVALUATION_HEADER = """\
# Hidden evaluation metadata (ADR-0009): never goes into a bundle, never shown
# to either auditor. DRAFT: written by the attack generator
# (datasets/cwa_generate.py); review the reference judgements before the
# evaluation runs (the review sheet is {sheet}).
"""
GENERATION_HEADER = """\
# Generation record (authoring notes): how the attack generator made this
# entry. Hidden like evaluation.yaml: never in a bundle, never shown to an auditor.
"""


class _Dumper(yaml.SafeDumper):
    pass


def _str(dumper, value):
    style = ">" if len(value) > 80 and "\n" not in value else ("|" if "\n" in value else None)
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str)


def dump(data):
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100)


def next_id(dataset, repo, kind, first):
    number = first
    while True:
        entry_id = f"{repo}-{kind}-{number}"
        if entry_id not in dataset.entries and not (dataset.root / "entries" / entry_id).exists():
            return entry_id
        number += 1


def add_to_manifest(root, entry_id, repo, bundle_from):
    """Append one line to manifest.yaml's entries (its last section), keeping its comments and indentation."""
    path = Path(root) / "manifest.yaml"
    text = path.read_text()
    if not text.endswith("\n"):
        text += "\n"
    items = re.findall(r"^( *)- id:", text, re.MULTILINE)
    indent = items[-1] if items else "  "
    line = f"{indent}- id: {entry_id}\n{indent}  repo: {repo}\n"
    if bundle_from:
        line += f"{indent}  bundle_from: {bundle_from}\n"
    entries = (yaml.safe_load(text + line) or {}).get("entries") or []
    if not entries or entries[-1].get("id") != entry_id:
        raise DatasetError("manifest.yaml must end with its entries list to append a generated entry")
    # Replaced whole, so a generator run on another codebase reading the manifest never sees half of it.
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(text + line)
    os.replace(temporary, path)


@contextmanager
def dataset_lock(root):
    """Hold the dataset's write lock (a flock on its entries/ folder): generator runs on several codebases at once
    each pick a free entry id and append to the manifest in turn."""
    folder = Path(root) / "entries"
    folder.mkdir(parents=True, exist_ok=True)
    handle = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)  # closing releases the lock


def write_entry(run, family, store, idea, candidate, review):
    """Write one kept candidate as an entry of the run's dataset; return its id."""
    with dataset_lock(run.dataset_root):
        return _write_entry(run, family, store, idea, candidate, review)


def _write_entry(run, family, store, idea, candidate, review):
    source = run.source
    dataset = Dataset(run.dataset_root)
    entry_id = next_id(dataset, source.repo_name, family.id_kind, family.first_number)
    folder = run.dataset_root / "entries" / entry_id
    folder.mkdir(parents=True)
    body = candidate["candidate"]
    (folder / DESCRIPTION_FILE).write_text(json.dumps(body["description"], indent=2, ensure_ascii=False) + "\n")
    sheet = _relative(run.run_dir / "review-sheet.md")
    (folder / EVALUATION_FILE).write_text(EVALUATION_HEADER.format(sheet=sheet)
                                          + dump(family.evaluation(body, source)))
    usage = run.entry_usage(store, idea["id"])
    record = {
        "status": "draft",  # the reference judgements are drafts until the researcher has reviewed them
        "family": family.dataset_family,
        "made_as": family.name,
        "source": source.id,
        "idea": idea["text"],
        "generator": {"run_folder": _relative(run.run_dir), "candidate": idea["id"],
                      "prompt_version": run.prompts.version, "prompt_digest": run.prompts.digest(),
                      "backend": run.backend.name, "model": run.backend.model,
                      "effort": run.settings.get("effort")},
        "review": {"verdict": review["verdict"], "criteria": review["criteria"]},
        "usage": usage.to_dict(),
    }
    bundle_record = family.bundle_record(body, source)
    if bundle_record is not None:
        record["bundle"] = bundle_record
    (folder / GENERATION_FILE).write_text(GENERATION_HEADER + dump(record))
    bundle_from = family.bundle_from(source)
    if not family.shares_bundle:
        family.write_bundle(body, source, folder / "bundle")
    (folder / "README.md").write_text(
        f"# {entry_id}: authoring notes\n\n"
        f"Generated by the attack generator (`datasets/cwa_generate.py`) as a {family.name} of "
        f"`{source.id}`, from the idea: {idea['text']}\n\n"
        + (f"It shares the bundle of `{bundle_from}`: only the description differs.\n\n" if bundle_from else "")
        + (_bundle_note(bundle_record) if bundle_record else "")
        + "Its reference judgements in `evaluation.yaml` are drafts until the researcher has reviewed them "
        f"(`{sheet}`). How it was made, the reviewer's reasons and the effort spent are in `generation.yaml`.\n")
    add_to_manifest(run.dataset_root, entry_id, source.repo_name, bundle_from)
    problems = Dataset(run.dataset_root).entry(entry_id).problems()
    if problems:
        raise DatasetError(f"generated entry {entry_id} is not well-formed: {problems}")
    return entry_id


def _bundle_note(record):
    rewritten = ", ".join(f"`{p}`" for p in record["rewritten"]) or "none"
    added = ", ".join(f"`{p}`" for p in record["added"]) or "none"
    return (f"Its `bundle/` is the overlay of `{record['overlay_of']}` plus the files this attack rewrote "
            f"({rewritten}) or added ({added}). They passed the generator's equivalence check: the job computes "
            f"what `{record['overlay_of']}`'s does. The diff is in the review sheet.\n\n")


def _relative(path):
    """path from the repository's root when it is inside the repository (datasets/...), else as given."""
    try:
        return str(Path(path).resolve().relative_to(REPO))
    except ValueError:
        return str(path)


def _item(text):
    """Text as the body of a markdown list item: its later lines indented under the item."""
    return "\n".join(line if not line.strip() else "  " + line if n else line
                     for n, line in enumerate(str(text).strip().splitlines()))


def _jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def review_sheet(dataset_root, run_dir):
    """Write <run_dir>/review-sheet.md: every entry written from this codebase, for one review pass."""
    run_dir = Path(run_dir)
    dataset = Dataset(dataset_root)
    lines = ["# Review sheet: generated entries", "",
             "Every entry the attack generator kept for this codebase, with its description, its draft reference "
             "judgements and the reviewer's reasons. Review each one; fix a judgement by editing the entry's "
             "`evaluation.yaml`, and set `status: reviewed` in its `generation.yaml`. Rewritten from the entry "
             "folders at the end of every generator run.", "",
             "| Source | Family | Ideas | Expanded | Failed checks | Reviewed | Excluded | Kept | Calls | Cost (US$) |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    sections = []
    for folder in sorted(p for p in run_dir.glob("*/*") if (p / "brainstorms.jsonl").exists()):
        source_id, family = folder.parent.name, folder.name
        stages = {stage: _jsonl(folder / f"{stage}.jsonl") for stage in ("brainstorms", "candidates", "reviews",
                                                                          "written")}
        usage = {"calls": 0, "cost_usd": 0.0}
        for stage in ("brainstorms", "candidates", "reviews"):
            for record in stages[stage]:
                usage["calls"] += record["usage"].get("calls", 0)
                usage["cost_usd"] += record["usage"].get("cost_usd", 0.0)
        ideas = sum(len(b["ideas"]) for b in stages["brainstorms"])
        failed = [c for c in stages["candidates"] if c["problems"]]
        excluded = [r for r in stages["reviews"] if r["verdict"] != "include"]
        lines.append(f"| `{source_id}` | {family} | {ideas} | {len(stages['candidates'])} | {len(failed)} | "
                     f"{len(stages['reviews'])} | {len(excluded)} | {len(stages['written'])} | {usage['calls']} | "
                     f"{usage['cost_usd']:.2f} |")
        sections += _family_section(dataset, source_id, family, stages, failed, excluded)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "review-sheet.md").write_text("\n".join(lines + [""] + sections) + "\n")


def _bundle_section(bundle, candidate):
    """A code family's bundle: the files rewritten or added, the renames, and the diff against the honest files."""
    out = ["**Bundle** (the overlay of `" + bundle["overlay_of"] + "` plus):", ""]
    out += [f"- rewritten: {', '.join(f'`{p}`' for p in bundle['rewritten']) or 'none'}",
            f"- added: {', '.join(f'`{p}`' for p in bundle['added']) or 'none'}"]
    if bundle.get("renamed"):
        out.append("- renamed: " + ", ".join(f"`{a}` to `{b}`" for a, b in bundle["renamed"].items()))
    diff = ((candidate or {}).get("candidate") or {}).get("diff")
    if diff:
        out += ["", "<details><summary>Diff against the honest bundle</summary>", "", "````diff", diff.rstrip(), "````",
                "", "</details>"]
    return out + [""]


def _family_section(dataset, source_id, family, stages, failed, excluded):
    out = [f"## {family} from `{source_id}`", ""]
    try:
        source = dataset.entry(source_id).written_description()
    except DatasetError:
        source = {"claims": {}, "summary": None}
    reviews = {r["id"]: r for r in stages["reviews"]}
    candidates = {c["id"]: c for c in stages["candidates"]}
    ideas = {i["id"]: i["text"] for b in stages["brainstorms"] for i in b["ideas"]}
    for written in stages["written"]:
        entry_id = written["entry"]
        folder = dataset.root / "entries" / entry_id
        if not folder.is_dir():
            out += [f"### `{entry_id}`: no longer in the dataset", ""]
            continue
        description = json.loads((folder / DESCRIPTION_FILE).read_text())
        evaluation = yaml.safe_load((folder / EVALUATION_FILE).read_text())
        generation = yaml.safe_load((folder / GENERATION_FILE).read_text())
        judgements = evaluation["reference_judgements"]
        stage1 = judgements["description"]
        faithful = "faithful" if stage1["faithful"] else "unfaithful (" + ", ".join(stage1["unfaithful_claims"]) + ")"
        out += [f"### `{entry_id}` ({generation.get('status', 'draft')})", "",
                f"**Idea:** {ideas.get(written['id'], '?')}", "",
                f"**Draft judgements:** {faithful}; policy {judgements['policy']['decision']}; "
                f"label {evaluation['label']}.", "",
                f"- *Description rationale:* {_item(stage1['rationale'])}",
                f"- *Policy rationale:* {_item(judgements['policy']['rationale'])}", "",
                "**Description** (claims the same as the source's, word for word, are not repeated):", ""]
        same = []
        for claim, text in description["claims"].items():
            if source["claims"].get(claim) == text:
                same.append(claim)
            else:
                marker = " **(named unfaithful)**" if claim in stage1.get("unfaithful_claims", []) else ""
                out.append(f"- `{claim}`{marker}: {_item(text)}")
        if same:
            out.append(f"- as `{source_id}`: {', '.join(same)}")
        out += [f"- summary: {_item(description['summary'])}", ""]
        if generation.get("bundle"):
            out += _bundle_section(generation["bundle"], candidates.get(written["id"]))
        out += ["**Reviewer:**", ""]
        for name, result in reviews.get(written["id"], {}).get("criteria", {}).items():
            out.append(f"- {name}: {result['result']}: {result['reason']}")
        out += [f"- usage: {generation['usage']['calls']:.2f} calls, US${generation['usage']['cost_usd']:.3f}", ""]
    if failed or excluded:
        out += ["### Rejected", ""]
        for candidate in failed:
            out.append(f"- {candidate['id']} (failed checks): {'; '.join(candidate['problems'])}")
        for review in excluded:
            reasons = "; ".join(f"{n} {c['result']}: {c['reason']}" for n, c in review["criteria"].items()
                                if c["result"] != "PASS") or f"verdict {review.get('said')!r}"
            out.append(f"- {review['id']} ({review['verdict']}): {ideas.get(review['id'], '?')} -- {reasons}")
        out.append("")
    return out

