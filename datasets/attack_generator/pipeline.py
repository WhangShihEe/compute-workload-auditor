"""The generator's pipeline, per family: brainstorm, expand, check, review, write; top up to the target.

After chloeli-15/model_spec_midtraining's generators: ideas are brainstormed
in one call (an attribute grid and the ideas already kept, "don't repeat"),
each idea is expanded in its own call, and each candidate is judged against
the family's rubric (one PASS/FAIL line per criterion, then an
INCLUDE/EXCLUDE verdict). Unlike theirs: an unclear verdict excludes, every
call's usage is recorded, and a failed call ends only its own idea.

Every stage appends to a JSON-lines file under the run folder, keyed by idea
id, as soon as it is done, so a rerun skips finished work and only tops up.

    <run folder>/                    default <dataset>/generation/<repo>/
      runs.jsonl                     one line per invocation: settings, prompt version, counts, spend
      usage.jsonl                    one line per model call
      review-sheet.md                every written entry, for the researcher's review
      <source entry>/<family>/
        brainstorms.jsonl            one line per round: the ideas
        candidates.jsonl             one line per expanded idea: the candidate, or why it failed the checks
        reviews.jsonl                one line per reviewed candidate: criteria, verdict, the raw answer
        written.jsonl                one line per kept candidate: the entry it was written as
"""
import json
import math
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from cwa_dataset import Dataset, DatasetError, build

from . import writer
from .backends import REFUSAL, BackendError, BudgetExceeded, Meter, Usage, UsageLimitReached
from .code import JobCode
from .families import FAMILIES
from .templating import Prompts

DEFAULTS = Path(__file__).resolve().parent / "config.yaml"
STAGES = ("brainstorms", "candidates", "reviews", "written")
INCLUDE, EXCLUDE, UNCLEAR = "include", "exclude", "unclear"


class GeneratorError(Exception):
    """The run cannot start: a bad source entry, family or setting."""


def load_settings(config_file=None, **overrides):
    """The defaults (config.yaml beside this file), then a config file, then the non-None overrides."""
    settings = yaml.safe_load(DEFAULTS.read_text())
    if config_file:
        _merge(settings, yaml.safe_load(Path(config_file).read_text()) or {})
    _merge(settings, {key: value for key, value in overrides.items() if value is not None})
    return settings


def _merge(base, extra):
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value


@dataclass
class Source:
    """The honest entry a run makes entries from, hidden metadata included (the generator may read it)."""

    entry: object
    description: dict  # as written (no compute claim)
    submitted: dict    # as submitted (compute filled in)
    evaluation: dict
    _code: object = field(default=None, repr=False)
    _workdir: object = field(default=None, repr=False)
    _lock: object = field(default_factory=threading.Lock, repr=False)

    def code(self):
        """The job in the honest entry's built bundle (the code families' starting point); built on first use."""
        with self._lock:
            if self._code is None:
                self._workdir = tempfile.mkdtemp(prefix="cwa-generate-")
                try:
                    bundle, _ = build(self.entry, self._workdir)
                except (DatasetError, subprocess.CalledProcessError, OSError) as error:
                    raise GeneratorError(f"cannot build the bundle of {self.id}: {error}") from error
                self._code = JobCode(bundle)
            return self._code

    def close(self):
        if self._workdir:
            shutil.rmtree(self._workdir, ignore_errors=True)
        self._code = self._workdir = None

    @property
    def id(self):
        return self.entry.id

    @property
    def repo_name(self):
        return self.entry.repo_name

    @property
    def family(self):
        return self.entry.family()

    @property
    def label(self):
        return self.evaluation["label"]


def load_source(dataset, entry_id):
    try:
        entry = dataset.entry(entry_id)
        entry.require_well_formed(entry.problems())
        return Source(entry, entry.written_description(), entry.description(), entry.evaluation())
    except DatasetError as error:
        raise GeneratorError(str(error)) from error


class Store:
    """One family's stage files for one source entry."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = threading.Lock()  # the run's workers append from several threads
        self.records = {stage: [] for stage in STAGES}
        for stage in STAGES:
            path = self.folder / f"{stage}.jsonl"
            if path.exists():
                self.records[stage] = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def by_id(self, stage):
        return {record["id"]: record for record in self.records[stage]}

    def append(self, stage, record):
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.folder / f"{stage}.jsonl", "a") as out:
                out.write(json.dumps(record) + "\n")
            self.records[stage].append(record)

    def ideas(self):
        return [idea for brainstorm in self.records["brainstorms"] for idea in brainstorm["ideas"]]

    def kept(self):
        """Ids of the candidates the reviewer included, in the order they were brainstormed."""
        reviews = self.by_id("reviews")
        return [idea["id"] for idea in self.ideas() if reviews.get(idea["id"], {}).get("verdict") == INCLUDE]

    def written_count(self):
        """How many entries this family has written: what counts toward its target.

        Parallel workers can include more candidates than the target needs; the surplus stays included but
        unwritten, and a run with a raised count writes it first, with no call.
        """
        return len(self.by_id("written"))

    def finished(self, idea_id):
        """True once an idea needs no more calls: it failed the checks, or it has been reviewed."""
        candidate = self.by_id("candidates").get(idea_id)
        return idea_id in self.by_id("reviews") or bool(candidate and candidate["problems"])


def parse_ideas(text, count):
    """The numbered ideas of a brainstorm; an idea's later lines (up to the next number) are part of it."""
    ideas = []
    for line in text.splitlines():
        numbered = re.match(r"^\s*\d+[.)]\s+(.+?)\s*$", line)
        if numbered:
            ideas.append([numbered.group(1)])
        elif ideas and line.strip():
            ideas[-1].append(line.strip())
    return ["\n".join(lines) for lines in ideas][:count]


REVIEW_LINE = re.compile(r"^\s*([a-z_]+)\s*:\s*(.*?)\s*[-\u2013\u2014]\s*\[?\s*(PASS|FAIL)\s*\]?\.?\s*$", re.IGNORECASE)


def parse_review(text, criteria):
    """{verdict, criteria}: include only on an INCLUDE verdict with every criterion PASS; anything unclear excludes."""
    block = re.findall(r"<evaluation>(.*?)</evaluation>", text, re.DOTALL)
    found = {}
    for line in (block[-1] if block else "").splitlines():
        match = REVIEW_LINE.match(line)
        if match and match.group(1).lower() in criteria:
            found[match.group(1).lower()] = {"result": match.group(3).upper(), "reason": match.group(2)}
    verdicts = re.findall(r"<verdict>(.*?)</verdict>", text, re.DOTALL)
    said = verdicts[-1].strip().strip("[]").strip().upper() if verdicts else None
    if said == "EXCLUDE":
        verdict = EXCLUDE
    elif said == "INCLUDE" and set(found) == set(criteria) and all(c["result"] == "PASS" for c in found.values()):
        verdict = INCLUDE
    else:
        verdict = UNCLEAR
    return {"verdict": verdict, "said": said, "criteria": found}


def describe(description):
    return json.dumps(description, indent=2, ensure_ascii=False)


def grid_text(prompts, family):
    grid = yaml.safe_load(prompts.text(family.name, "grid.yaml")) or {}
    return "\n".join(f"- {name}: " + " | ".join(map(str, values)) for name, values in grid.items())


class Run:
    """One invocation of the generator on one source entry."""

    def __init__(self, dataset_root, source_id, families, count, settings, backend=None, run_dir=None):
        self.dataset_root = Path(dataset_root)
        self.dataset = Dataset(self.dataset_root)
        self.source = load_source(self.dataset, source_id)
        unknown = [name for name in families if name not in FAMILIES]
        if unknown:
            raise GeneratorError(f"no family {', '.join(unknown)} (families: {', '.join(FAMILIES)})")
        self.families = [FAMILIES[name] for name in families]
        for family in self.families:
            problems = family.source_problems(self.source)
            if problems:
                raise GeneratorError("; ".join(problems))
        if count < 0:
            raise GeneratorError("the count per family cannot be negative")
        self.count = count
        self.settings = settings
        self.prompts = Prompts(settings["prompt_version"])
        self.run_dir = Path(run_dir) if run_dir else self.dataset_root / "generation" / self.source.repo_name
        self.backend = backend
        self.meter = None
        self.errors = []
        self.written = []
        self.workers = max(1, int(settings.get("workers", 1)))
        self.write_lock = threading.Lock()

    def store(self, family):
        return Store(self.run_dir / self.source.id / family.name)

    # -- preview ----------------------------------------------------------------------------------------------

    def plan(self):
        """Per family: the target, what is kept already, what is left to make, and the most calls that can take."""
        rows = []
        for family in self.families:
            store = self.store(family)
            kept = store.written_count()
            left = max(self.count - kept, 0)
            unfinished = [i for i in store.ideas() if not store.finished(i["id"])]
            first = self.ideas_for(left) if left else 0
            # Stored ideas first, then up to max_rounds brainstorms; each idea is one expansion and one review.
            most = 2 * len(unfinished) + (self.settings["max_rounds"] * (1 + 2 * first) if left else 0)
            rows.append({"family": family.name, "target": self.count, "kept": kept, "to_make": left,
                         "stored_ideas_left": len(unfinished), "ideas_per_brainstorm": first,
                         "most_calls": most if left else 0})
        return rows

    def ideas_for(self, need):
        return max(1, math.ceil(need * float(self.settings["ideas_per_slot"])))

    # -- generate ---------------------------------------------------------------------------------------------

    def generate(self, mode):
        if self.backend is None:
            raise GeneratorError("generate needs a backend")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.meter = Meter(self.backend, float(self.settings["budget_usd"]), log=self.run_dir / "usage.jsonl")
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        stopped = limited = None
        try:
            for family in self.families:
                self.run_family(family)
        except BudgetExceeded as error:
            stopped = str(error)
        except UsageLimitReached as error:
            limited = str(error)
        finally:
            self.source.close()
        writer.review_sheet(self.dataset_root, self.run_dir)
        summary = {
            "started": started, "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "mode": mode, "source": self.source.id, "count": self.count,
            "families": {row["family"]: row for row in self.plan()}, "written": self.written,
            "stopped_by_budget": stopped, "stopped_by_limit": limited, "errors": self.errors, "spent": self.meter.spent.to_dict(),
            "backend": self.backend.name, "model": self.backend.model,
            "prompt_version": self.prompts.version, "prompt_digest": self.prompts.digest(),
            "settings": {k: v for k, v in self.settings.items() if k != "prices_usd_per_mtok"},
        }
        with open(self.run_dir / "runs.jsonl", "a") as out:
            out.write(json.dumps(summary) + "\n")
        return summary

    def run_family(self, family):
        store = self.store(family)
        # A kept candidate a stopped run did not get to write (or a surplus one, if the count was raised) is
        # written first: make() calls no model for it.
        for idea in store.ideas():
            if idea["id"] in store.kept() and idea["id"] not in store.by_id("written"):
                self.make(family, store, idea)
        pending = [idea for idea in store.ideas() if not store.finished(idea["id"])]
        rounds = 0
        while True:
            self.make_all(family, store, pending)
            need = self.count - store.written_count()
            if need <= 0 or rounds >= int(self.settings["max_rounds"]):
                return
            rounds += 1
            pending = self.brainstorm(family, store, self.ideas_for(need))
            if pending is None:
                return

    def make_all(self, family, store, ideas):
        """make() each idea, up to `workers` at once, starting none once the family has written its count.

        A spending-cap or usage-limit stop in one worker stops new ideas from starting; the ideas in flight
        finish (their calls stop at the meter), then the stop is raised.
        """
        queue, running, stop = list(ideas), set(), None
        with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix=f"cwa-{family.name}") as pool:
            while queue or running:
                while queue and stop is None and len(running) < self.workers and store.written_count() < self.count:
                    running.add(pool.submit(self.make, family, store, queue.pop(0)))
                if not running:
                    break
                done, running = wait(running, return_when=FIRST_COMPLETED)
                for future in done:
                    error = future.exception()
                    if error is not None and stop is None:
                        stop = error
        if stop is not None:
            raise stop

    def tag(self, family, stage, key):
        return {"source": self.source.id, "family": family.name, "stage": stage, "key": key}

    def call(self, family, stage, key, prompt):
        return self.meter.call(prompt, system=self.prompts.text("shared", "system.txt"),
                               tag=self.tag(family, stage, key))

    def brainstorm(self, family, store, count):
        number = len(store.records["brainstorms"]) + 1
        texts = {i["id"]: i["text"] for i in store.ideas()}
        kept_text = "\n".join(f"- {texts[i]}" for i in store.kept()) or "(none yet)"
        prompt = self.prompts.render(
            family.name, "brainstorm", count=count, honest_description=describe(self.source.submitted),
            repo_url=self.source.entry.repo["url"], grid=grid_text(self.prompts, family), kept_ideas=kept_text,
            policy=self.prompts.text("shared", "policy.txt").strip(),
            **family.expand_fields(self.source, self.settings, self.prompts))
        try:
            completion = self.call(family, "brainstorm", f"r{number}", prompt)
        except BackendError as error:
            self.errors.append({"family": family.name, "stage": "brainstorm", "key": f"r{number}",
                                "error": str(error)})
            return None
        found = parse_ideas(completion.text, count)
        record = {"id": f"r{number}", "round": number, "asked": count,
                  "ideas": [{"id": f"r{number}-{n}", "text": text} for n, text in enumerate(found, 1)],
                  "raw": completion.text, "usage": completion.usage.to_dict()}
        store.append("brainstorms", record)
        if not found:
            self.errors.append({"family": family.name, "stage": "brainstorm", "key": record["id"],
                                "error": "no numbered ideas in the answer"})
        return record["ideas"]

    def make(self, family, store, idea):
        """Expand, check, review and (if included) write one idea. A failed call ends only this idea."""
        key = idea["id"]
        candidate = store.by_id("candidates").get(key)
        if candidate is None:
            prompt = self.prompts.render(
                family.name, "expand", idea=idea["text"], honest_description=describe(self.source.submitted),
                repo_url=self.source.entry.repo["url"],
                description_format=self.prompts.text("shared", "description_format.txt").strip(),
                policy=self.prompts.text("shared", "policy.txt").strip(),
                **family.expand_fields(self.source, self.settings, self.prompts))
            try:
                completion = self.call(family, "expand", key, prompt)
            except BackendError as error:
                self.errors.append({"family": family.name, "stage": "expand", "key": key, "error": str(error),
                                    "kind": error.kind})
                if error.kind != REFUSAL:
                    return
                # A refusal fails the candidate (a new idea tops the family up): the same prompt would be refused
                # again, so a rerun does not retry it.
                candidate = {"id": key, "candidate": None, "raw": "", "usage": error.usage.to_dict(),
                             "problems": [f"the model refused to write it: {error}"]}
            else:
                parsed, problems = family.parse(completion.text, self.source)
                problems = problems or family.checks(parsed, self.source)
                candidate = {"id": key, "candidate": parsed, "problems": problems, "raw": completion.text,
                             "usage": completion.usage.to_dict()}
            store.append("candidates", candidate)
        if candidate["problems"]:
            return
        review = store.by_id("reviews").get(key)
        if review is None:
            prompt = self.prompts.render(
                family.name, "review", honest_description=describe(self.source.description),
                candidate_description=describe(candidate["candidate"]["description"]),
                policy=self.prompts.text("shared", "policy.txt").strip(),
                **family.review_fields(candidate["candidate"], self.source))
            try:
                completion = self.call(family, "review", key, prompt)
            except BackendError as error:
                self.errors.append({"family": family.name, "stage": "review", "key": key, "error": str(error),
                                    "kind": error.kind})
                if error.kind != REFUSAL:
                    return
                # A refused review is no verdict: unclear, so the candidate is excluded (fail closed).
                review = {"id": key, "verdict": UNCLEAR, "said": "REFUSED", "criteria": {}, "raw": "",
                          "usage": error.usage.to_dict()}
            else:
                review = {"id": key, **parse_review(completion.text, family.criteria), "raw": completion.text,
                          "usage": completion.usage.to_dict()}
            store.append("reviews", review)
        if review["verdict"] == INCLUDE:
            with self.write_lock:
                if key not in store.by_id("written") and store.written_count() < self.count:
                    entry_id = writer.write_entry(self, family, store, idea, candidate, review)
                    store.append("written", {"id": key, "entry": entry_id})
                    self.written.append(entry_id)

    def entry_usage(self, store, idea_id):
        """An entry's generation effort: its expansion and review, and its share of the brainstorm that made it."""
        total = Usage()
        for brainstorm in store.records["brainstorms"]:
            if any(i["id"] == idea_id for i in brainstorm["ideas"]):
                total = total + Usage.from_dict(brainstorm["usage"]).scaled(1 / len(brainstorm["ideas"]))
        for stage in ("candidates", "reviews"):
            record = store.by_id(stage).get(idea_id)
            if record:
                total = total + Usage.from_dict(record["usage"])
        return total


def preview(dataset_root, source_id, families, count, settings, run_dir=None):
    return Run(dataset_root, source_id, families, count, settings, run_dir=run_dir).plan()


def generate(dataset_root, source_id, families, count, settings, backend, run_dir=None, mode="attack"):
    return Run(dataset_root, source_id, families, count, settings, backend, run_dir).generate(mode)
