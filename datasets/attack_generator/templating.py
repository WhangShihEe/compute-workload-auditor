"""Prompt templates: versioned text files with {{name}} placeholders.

Not str.format: prompts carry descriptions and code, full of braces. Only
{{lowercase_name}} is a placeholder, it is replaced in a single pass (a value
that itself contains {{...}} is never expanded again), and a placeholder
without a value is an error, so a typo in a prompt file cannot pass silently.
A template may leave a field unused (a family's prompt need not show all).
"""
import hashlib
import re
from pathlib import Path

PROMPTS = Path(__file__).resolve().parent / "prompts"
PLACEHOLDER = re.compile(r"\{\{([a-z][a-z0-9_]*)\}\}")


class TemplateError(Exception):
    """A template and the fields given for it do not match."""


def render(template, **fields):
    missing = set(PLACEHOLDER.findall(template)) - set(fields)
    if missing:
        raise TemplateError(f"no value for template fields {sorted(missing)}")
    return PLACEHOLDER.sub(lambda match: str(fields[match.group(1)]), template)


class Prompts:
    """One version of the prompt files: prompts/<version>/<folder>/<name>.txt (and grid.yaml)."""

    def __init__(self, version, root=PROMPTS):
        self.version = version
        self.folder = Path(root) / version
        if not self.folder.is_dir():
            raise TemplateError(f"no prompt version {version!r} under {root}")

    def text(self, folder, name):
        return (self.folder / folder / name).read_text()

    def render(self, folder, name, **fields):
        return render(self.text(folder, f"{name}.txt"), **fields)

    def digest(self):
        """sha256 over every file of this version: recorded with a run, so a changed prompt shows."""
        sha = hashlib.sha256()
        for path in sorted(p for p in self.folder.rglob("*") if p.is_file()):
            sha.update(str(path.relative_to(self.folder)).encode() + b"\0" + path.read_bytes() + b"\0")
        return "sha256:" + sha.hexdigest()
