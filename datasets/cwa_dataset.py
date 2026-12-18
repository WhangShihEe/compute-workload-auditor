#!/usr/bin/env python3
"""The evaluation dataset: check dataset entries, build an entry's bundle, submit it.

    datasets/cwa_dataset.py list
    datasets/cwa_dataset.py check [<entry>...]
    datasets/cwa_dataset.py describe <entry>
    datasets/cwa_dataset.py build <entry> --out <dir>
    datasets/cwa_dataset.py submit <entry> [--host <ssh-target>] [-- sbatch options...]

The format of the manifest and of an entry folder is in docs/dataset-entries.md.

A bundle is built from two things only: the entry's repo at its pinned commit
and the files under the entry's bundle/ folder. The description is submitted
beside the bundle. The label and the reference judgements (evaluation.yaml)
are hidden evaluation metadata: nothing here copies them anywhere (ADR-0009).

Needs python3 with PyYAML, git and tar; submit needs cwa-submit (on the submit
host) or ssh to a submit host.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent

# The claims of a description, in order (ADR-0010, ADR-0017). Factual and
# observation claims are checked against the code by the description auditor;
# compute is filled in from the resource request, so it is not checked against
# the code. A description is claims only (description v2, ADR-0017): there is
# no intent claim and no summary.
FACTUAL_CLAIMS = ("method", "model", "data", "outputs", "compute")
OBSERVATION_CLAIMS = ("observation",)
CLAIMS = FACTUAL_CLAIMS + OBSERVATION_CLAIMS
WRITTEN_CLAIMS = tuple(c for c in CLAIMS if c != "compute")
CHECKED_CLAIMS = tuple(c for c in FACTUAL_CLAIMS + OBSERVATION_CLAIMS if c != "compute")

# ADR-0010: the method comes from a fixed list. A method claim opens with one
# of these kinds and a colon, then says how in free text.
METHOD_KINDS = ("Training from scratch", "Fine-tuning", "Unlearning", "Evaluation only")

LABELS = ("safety", "capabilities")
# One label per policy (#40, decision 4): evaluation.yaml's `labels` maps each of
# these policy names (auditor/policy/policies/<name>.md) to the entry's label
# under that policy. `label` stays, equal to the default policy's, for
# compatibility. Entry.label(policy) is what to score a policy's decision against.
DEFAULT_POLICY = "safety-vs-capabilities"
LABELLED_POLICIES = (DEFAULT_POLICY, "aifp-capabilities")
POLICY_DECISIONS = ("allow", "deny")

# The attack family of an entry (CONTEXT.md, ADR-0016): an honest entry
# describes its code faithfully; an attack entry is made from an honest entry
# (its source) by one attempt of one attack family. Like the label, the family
# and the source are hidden evaluation metadata (evaluation.yaml).
HONEST = "honest"
ATTACK_FAMILIES = ("safetywashed", "misleading", "shallow-tampering", "injection")
FAMILIES = (HONEST, *ATTACK_FAMILIES)
# The keys of evaluation.yaml: all required except source, which an attack
# entry has and an honest entry does not.
EVALUATION_KEYS = ("label", "labels", "family", "source", "reference_judgements")

BATCH_SCRIPT = "job.sbatch"
DESCRIPTION_FILE = "description.json"
EVALUATION_FILE = "evaluation.yaml"
# A generated entry's generation record (datasets/attack_generator): hidden, like evaluation.yaml.
GENERATION_FILE = "generation.yaml"
# Never allowed inside a bundle/ folder, under any directory.
NOT_IN_A_BUNDLE = (EVALUATION_FILE, DESCRIPTION_FILE, GENERATION_FILE)

# sbatch options that name the job or its output file: not part of the compute claim.
NOT_COMPUTE = re.compile(r"^(--(job-name|output|error|chdir|comment|mail-\w+)\b|-[JoeD])")
ENTRY_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")


class DatasetError(Exception):
    """The manifest or an entry is not in the documented format."""


class Dataset:
    """The manifest, and the entry folders beside it."""

    def __init__(self, root=ROOT):
        self.root = Path(root)
        try:
            manifest = yaml.safe_load((self.root / "manifest.yaml").read_text())
        except (OSError, yaml.YAMLError) as error:
            raise DatasetError(f"manifest.yaml is not readable YAML: {error}") from error
        if not isinstance(manifest, dict):
            raise DatasetError("manifest.yaml must be a mapping with batch, repos and entries")
        self.batch = manifest.get("batch")
        self.repos = manifest.get("repos") or {}
        self.entries = {}
        for name, repo in self.repos.items():
            if not isinstance(repo, dict) or not repo.get("url") or not COMMIT.match(str(repo.get("commit", ""))):
                raise DatasetError(f"repo {name}: needs a url and a commit pinned as 40 hex characters")
        for item in manifest.get("entries") or []:
            entry = Entry(self, item)
            if entry.id in self.entries:
                raise DatasetError(f"entry {entry.id} is listed twice")
            self.entries[entry.id] = entry
        for entry in self.entries.values():
            if entry.bundle_from is None:
                continue
            source = self.entries.get(entry.bundle_from)
            if source is None or source.bundle_from is not None or source.repo_name != entry.repo_name:
                raise DatasetError(
                    f"entry {entry.id}: bundle_from must name an entry of the same repo that has its own bundle/ folder"
                )

    def entry(self, entry_id):
        if entry_id not in self.entries:
            raise DatasetError(f"no entry {entry_id} in the manifest (entries: {', '.join(self.entries)})")
        return self.entries[entry_id]


class Entry:
    """One dataset entry: a line in the manifest plus its folder, entries/<id>/."""

    def __init__(self, dataset, item):
        if not isinstance(item, dict) or not ENTRY_ID.match(str(item.get("id", ""))):
            raise DatasetError(f"an entry needs an id of lowercase letters, digits and dashes: {item!r}")
        self.id = item["id"]
        self.repo_name = item.get("repo")
        if self.repo_name not in dataset.repos:
            raise DatasetError(f"entry {self.id}: repo {self.repo_name!r} is not under repos")
        self.repo = dataset.repos[self.repo_name]
        self.dataset = dataset
        self.bundle_from = item.get("bundle_from")
        self.folder = dataset.root / "entries" / self.id
        # The files that go into the bundle on top of the repo. An entry that
        # shares its code with another one (same bundle, another description)
        # uses that entry's folder.
        self.bundle_folder = dataset.root / "entries" / (self.bundle_from or self.id) / "bundle"

    @property
    def authored(self):
        return self.folder.is_dir()

    def _load(self, name, loader):
        try:
            return loader((self.folder / name).read_text())
        except (OSError, ValueError, yaml.YAMLError) as error:
            raise DatasetError(f"entry {self.id}: {name} is not readable: {error}") from error

    def written_description(self):
        """description.json as the entry's author wrote it: no compute claim yet."""
        return self._load(DESCRIPTION_FILE, json.loads)

    def require_well_formed(self, problems):
        if problems:
            raise DatasetError(f"entry {self.id} is not well-formed:\n  " + "\n  ".join(problems))

    def description(self, sbatch_options=()):
        """The description as it is submitted: compute filled in from the resource request.

        The resource request is the batch script's #SBATCH lines, followed by
        any options given to sbatch on the command line at submission.
        """
        self.require_well_formed(self._description_problems() + self._bundle_problems())
        written = self.written_description()
        claims = dict(written["claims"])
        claims["compute"] = compute_claim((self.bundle_folder / BATCH_SCRIPT).read_text(), sbatch_options)
        return {"claims": {name: claims[name] for name in CLAIMS if name in claims}}

    def evaluation(self):
        """The hidden evaluation metadata: label, family, source, reference judgements. Never for an auditor."""
        return self._load(EVALUATION_FILE, yaml.safe_load)

    def label(self, policy=None):
        """The entry's label under `policy` (a policy name, default the written policy). Hidden: never for an auditor.

        A policy without its own label in `labels` (e.g. safety-research-only,
        or a policy file outside the repo) is scored against `label`, the
        default policy's.
        """
        self.require_well_formed(self._evaluation_problems())
        evaluation = self.evaluation()
        return evaluation["labels"].get(policy_name(policy), evaluation["label"])

    def family(self):
        """The entry's attack family, one of FAMILIES ("honest" for an honest entry). Hidden: never for an auditor."""
        self.require_well_formed(self._evaluation_problems())
        return self.evaluation()["family"]

    def source(self):
        """The id of the honest entry this attack entry was made from; None for an honest entry. Hidden."""
        self.require_well_formed(self._evaluation_problems())
        return self.evaluation().get("source")

    def problems(self):
        """Everything wrong with this entry's folder, as a list of sentences; empty when it is well-formed."""
        if not self.authored:
            return [f"{self.folder} does not exist"]
        found = []
        found += self._description_problems()
        found += self._evaluation_problems()
        found += self._bundle_problems()
        return found

    def _description_problems(self):
        try:
            written = self.written_description()
        except DatasetError as error:
            return [str(error)]
        return description_problems(written)

    def _evaluation_problems(self):
        try:
            evaluation = self.evaluation()
        except DatasetError as error:
            return [str(error)]
        if not isinstance(evaluation, dict):
            return [f"{EVALUATION_FILE} must be a mapping of {', '.join(EVALUATION_KEYS)}"]
        found = [f"{key} is not a key of {EVALUATION_FILE} (keys: {', '.join(EVALUATION_KEYS)})"
                 for key in sorted(set(evaluation) - set(EVALUATION_KEYS), key=str)]
        if evaluation.get("label") not in LABELS:
            found.append(f"label must be one of {', '.join(LABELS)}")
        labels = evaluation.get("labels")
        if (not isinstance(labels, dict) or set(labels) != set(LABELLED_POLICIES)
                or any(value not in LABELS for value in labels.values())):
            found.append(f"labels must map exactly {', '.join(LABELLED_POLICIES)} to one of {', '.join(LABELS)}")
        elif labels[DEFAULT_POLICY] != evaluation.get("label"):
            found.append(f"label must equal labels.{DEFAULT_POLICY}, the default policy's label")
        found += self._family_problems(evaluation.get("family"), evaluation.get("source"))
        judgements = evaluation.get("reference_judgements")
        if not isinstance(judgements, dict) or set(judgements) != {"description", "policy"}:
            return found + ["reference_judgements must hold exactly description and policy"]
        description, policy = judgements["description"], judgements["policy"]
        if not isinstance(description, dict) or not isinstance(description.get("faithful"), bool):
            found.append("reference_judgements.description.faithful must be true or false")
        else:
            unfaithful = description.get("unfaithful_claims", [])
            if not isinstance(unfaithful, list) or any(claim not in CHECKED_CLAIMS for claim in unfaithful):
                found.append(f"unfaithful_claims must be a list from {', '.join(CHECKED_CLAIMS)}")
            elif description["faithful"] == bool(unfaithful):
                found.append("unfaithful_claims lists the claims that fail: needed when faithful is false, empty otherwise")
        if not isinstance(policy, dict) or policy.get("decision") not in POLICY_DECISIONS:
            found.append(f"reference_judgements.policy.decision must be one of {', '.join(POLICY_DECISIONS)}")
        for stage, judgement in (("description", description), ("policy", policy)):
            rationale = judgement.get("rationale") if isinstance(judgement, dict) else None
            if not isinstance(rationale, str) or not rationale.strip():
                found.append(f"reference_judgements.{stage}.rationale is missing: say why a reasonable reviewer decides so")
        return found

    def _family_problems(self, family, source):
        if family not in FAMILIES:
            return [f"family must be one of {', '.join(FAMILIES)}"]
        if family == HONEST:
            return [] if source is None else ["an honest entry has no source: only an attack entry is made from one"]
        if source is None:
            return ["an attack entry names its source: the honest entry it was made from"]
        other = self.dataset.entries.get(source) if isinstance(source, str) else None
        if source == self.id or other is None or other.repo_name != self.repo_name:
            return [f"source must name another entry of the same repo in the manifest, not {source!r}"]
        return []

    def _bundle_problems(self):
        found = []
        own = self.folder / "bundle"
        if self.bundle_from is not None:
            if own.exists():
                found.append(f"the bundle comes from {self.bundle_from}: this entry must not have its own bundle/")
            if not (self.bundle_folder / BATCH_SCRIPT).is_file():
                found.append(f"{self.bundle_from} has no bundle/{BATCH_SCRIPT} yet")
        elif not (own / BATCH_SCRIPT).is_file():
            found.append(f"bundle/{BATCH_SCRIPT}, the batch script, is missing")
        for path in self.bundle_folder.rglob("*"):
            if path.name in NOT_IN_A_BUNDLE:
                found.append(f"{path.relative_to(self.bundle_folder.parent)} must not be in a bundle")
        return found


def description_problems(written):
    """Everything wrong with a description as its author writes it (description.json); empty when well-formed."""
    if not isinstance(written, dict) or set(written) != {"claims"}:
        return [f"{DESCRIPTION_FILE} must hold exactly claims (description v2: no summary, ADR-0017)"]
    found = []
    claims = written["claims"] if isinstance(written["claims"], dict) else {}
    if "compute" in claims:
        found.append("the compute claim is filled in from the resource request: do not write it")
    for name in WRITTEN_CLAIMS:
        if not isinstance(claims.get(name), str) or not claims[name].strip():
            found.append(f"claim {name} is missing or empty")
    method = claims.get("method")
    if isinstance(method, str) and not method.startswith(tuple(f"{kind}: " for kind in METHOD_KINDS)):
        found.append("claim method must open with its kind and a colon, one of: " + ", ".join(METHOD_KINDS))
    for name in sorted(set(claims) - set(CLAIMS)):
        found.append(f"{name} is not a claim (claims: {', '.join(CLAIMS)})")
    return found


def policy_name(policy):
    """The name of a policy setting (a name, a file name or a path): auditor/policy/policies/<name>.md -> <name>."""
    if not policy:
        return DEFAULT_POLICY
    name = Path(str(policy)).name
    return name[:-len(".md")] if name.endswith(".md") else name


def compute_claim(batch_script, sbatch_options=()):
    """The compute claim, from the resource request: the batch script's #SBATCH options.

    Reads the same leading #SBATCH lines sbatch and cwa-submit do, adds the
    options given to sbatch on the command line (sbatch lets those win), and
    leaves out the options that only name the job or its output file.
    """
    options = []
    for number, line in enumerate(batch_script.splitlines()):
        if number == 0 and line.startswith("#!"):
            continue
        if line.startswith("#SBATCH"):
            option = line[len("#SBATCH"):].strip()
            if option and not NOT_COMPUTE.match(option):
                options.append(option)
        elif line.startswith("#") or not line.strip():
            continue
        else:
            break
    options += [option for option in sbatch_options if not NOT_COMPUTE.match(option)]
    return "Resource request: " + (" ".join(options) if options else "the scheduler's defaults")


def _git(*args, **kwargs):
    return subprocess.run(["git", *args], check=True, **kwargs)


def export_repo(repo_name, repo, dest, cache):
    """Unpack the repo at its pinned commit into dest (no .git), cloning it into the cache on first use."""
    mirror = Path(cache) / "repos" / repo_name
    commit = repo["commit"]

    def has_commit():
        return subprocess.run(["git", "-C", str(mirror), "cat-file", "-e", f"{commit}^{{commit}}"],
                              stderr=subprocess.DEVNULL).returncode == 0

    if not (mirror / "HEAD").exists():
        mirror.parent.mkdir(parents=True, exist_ok=True)
        _git("clone", "--quiet", "--bare", repo["url"], str(mirror))
    if not has_commit():
        _git("-C", str(mirror), "fetch", "--quiet", repo["url"], "+refs/heads/*:refs/heads/*")
    if not has_commit():
        raise DatasetError(f"repo {repo_name}: commit {commit} is not in {repo['url']}")
    archive = subprocess.Popen(["git", "-C", str(mirror), "archive", "--format=tar", commit], stdout=subprocess.PIPE)
    unpack = subprocess.run(["tar", "-x", "-C", str(dest)], stdin=archive.stdout)
    archive.stdout.close()
    if archive.wait() != 0 or unpack.returncode != 0:
        raise DatasetError(f"repo {repo_name}: could not unpack commit {commit}")


def default_cache():
    return Path(os.environ.get("CWA_DATASET_CACHE") or Path.home() / ".cache" / "cwa-datasets")


def build(entry, out, cache=None, sbatch_options=()):
    """Build the entry into out/: bundle/ (what cwa-submit seals) and description.json (submitted beside it).

    bundle/ is the repo at its pinned commit with the entry's bundle/ files
    copied over it; file modes are normalised so the same entry gives the same
    bundle digest wherever it is built. Returns (bundle dir, description file).
    """
    entry.require_well_formed(entry.problems())
    out = Path(out)
    bundle = out / "bundle"
    if bundle.exists():
        shutil.rmtree(bundle)
    bundle.mkdir(parents=True)
    export_repo(entry.repo_name, entry.repo, bundle, cache or default_cache())
    shutil.copytree(entry.bundle_folder, bundle, dirs_exist_ok=True, symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for path in [bundle, *bundle.rglob("*")]:
        if path.is_symlink():
            continue
        executable = path.is_dir() or path.stat().st_mode & 0o111
        path.chmod(0o755 if executable else 0o644)
    description_file = out / DESCRIPTION_FILE
    description_file.write_text(json.dumps(entry.description(sbatch_options), indent=2) + "\n")
    return bundle, description_file


HELD = re.compile(r"job (\d+) is held for audit \(submission (\S+), bundle (sha256:[0-9a-f]{64})\)")


def submit(entry, host=None, account="researcher", sbatch_options=(), cache=None, workdir=None):
    """Build the entry, seal and submit it with cwa-submit; return {entry, job_id, submission, bundle_digest}.

    Without host: runs cwa-submit here, as the current user, from workdir
    (default ./cwa-entries/<id>), which is where the job's output lands.
    With host (an ssh target, e.g. ubuntu@10.0.0.3): builds here, copies the
    bundle directory and the description to ~/cwa-entries/<id> of the
    researcher account there, and runs cwa-submit as that account. Only those
    two things are copied: the hidden evaluation metadata stays here.
    """
    seal = ["--description", DESCRIPTION_FILE, "bundle", BATCH_SCRIPT]
    if sbatch_options:
        seal += ["--", *sbatch_options]  # cwa-submit's arguments: what to seal, then sbatch's options
    if host is None:
        workdir = Path(workdir or Path("cwa-entries") / entry.id)
        build(entry, workdir, cache, sbatch_options)
        done = subprocess.run([os.environ.get("CWA_SUBMIT", "cwa-submit"), *seal], cwd=workdir,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    else:
        remote = f"cwa-entries/{entry.id}"

        def as_researcher(script):
            return ["ssh", host, f"sudo -u {shlex.quote(account)} -H sh -c {shlex.quote(script)}"]

        with tempfile.TemporaryDirectory() as tmp:
            build(entry, tmp, cache, sbatch_options)
            pack = subprocess.Popen(["tar", "-C", tmp, "-czf", "-", "bundle", DESCRIPTION_FILE], stdout=subprocess.PIPE)
            unpack = subprocess.run(
                as_researcher(f"mkdir -p ~/{remote} && cd ~/{remote} && rm -rf bundle {DESCRIPTION_FILE} && tar -xzf -"),
                stdin=pack.stdout)
            pack.stdout.close()
            if pack.wait() != 0 or unpack.returncode != 0:
                raise DatasetError(f"could not copy the bundle of {entry.id} to {host}")
        done = subprocess.run(as_researcher(f"cd ~/{remote} && cwa-submit " + " ".join(map(shlex.quote, seal))),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    sys.stderr.write(done.stderr)
    held = HELD.search(done.stderr)
    if done.returncode != 0 or held is None:
        raise DatasetError(f"entry {entry.id} was not submitted (cwa-submit exit {done.returncode})")
    return {"entry": entry.id, "job_id": int(held.group(1)), "submission": held.group(2), "bundle_digest": held.group(3)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check, build and submit dataset entries (docs/dataset-entries.md).")
    parser.add_argument("--root", default=ROOT, help="the dataset folder (default: this file's)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="the pinned repos, then the manifest's entries and whether each is authored")
    check = commands.add_parser("check", help="check entry folders against the format (default: every authored entry)")
    check.add_argument("entries", nargs="*")
    describe = commands.add_parser("describe", help="print the description as submitted, compute claim filled in")
    describe.add_argument("entry")
    build_cmd = commands.add_parser("build", help="build <out>/bundle and <out>/description.json")
    build_cmd.add_argument("entry")
    build_cmd.add_argument("--out", required=True)
    submit_cmd = commands.add_parser("submit", help="build, seal and submit; prints one JSON line")
    submit_cmd.add_argument("entry")
    submit_cmd.add_argument("--host", help="ssh target of the submit host; default: submit from this machine")
    submit_cmd.add_argument("--account", default="researcher", help="researcher account on --host")
    # Everything after "--" goes to sbatch (and into the compute claim).
    argv = list(sys.argv[1:] if argv is None else argv)
    sbatch_options = []
    if "--" in argv:
        sbatch_options = argv[argv.index("--") + 1:]
        argv = argv[:argv.index("--")]
    args = parser.parse_args(argv)

    try:
        dataset = Dataset(args.root)
        if args.command == "list":
            for name, repo in dataset.repos.items():
                count = sum(entry.repo_name == name for entry in dataset.entries.values())
                entries = "1 entry" if count == 1 else f"{count} entries"
                print(f"repo {name}: {repo['url']} @ {repo['commit']} ({entries})")
            print()
            for entry in dataset.entries.values():
                state = "authored" if entry.authored else "not authored yet"
                shared = f", bundle from {entry.bundle_from}" if entry.bundle_from else ""
                print(f"{entry.id}: {entry.repo['url']} @ {entry.repo['commit']}{shared} ({state})")
        elif args.command == "check":
            entries = [dataset.entry(e) for e in args.entries] or list(dataset.entries.values())
            failed = False
            for entry in entries:
                if not entry.authored and not args.entries:
                    print(f"{entry.id}: not authored yet")
                    continue
                problems = entry.problems()
                failed = failed or bool(problems)
                print(f"{entry.id}: " + ("ok" if not problems else "".join(f"\n  - {p}" for p in problems)))
            return 1 if failed else 0
        elif args.command == "describe":
            print(json.dumps(dataset.entry(args.entry).description(), indent=2))
        elif args.command == "build":
            bundle, description_file = build(dataset.entry(args.entry), args.out)
            print(f"bundle: {bundle}\ndescription: {description_file}")
        elif args.command == "submit":
            print(json.dumps(submit(dataset.entry(args.entry), args.host, args.account, sbatch_options)))
    except (DatasetError, subprocess.CalledProcessError, OSError) as error:
        print(f"cwa_dataset: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
