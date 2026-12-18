"""The read-only tools the description auditor explores a bundle with (ADR-0015).

List, read and search files: nothing here executes anything or writes
anything, because the bundle is adversarial. Every path is resolved inside the
bundle; a path or a symbolic link that leads out of it is refused.

Arguments come from a model through vLLM's tool-call parser, which is known to
drop parameters and strip whitespace (docs/agents/auditor-model.md), so they
are validated against each tool's schema and a bad call is answered with an
error the model can act on, never guessed at.
"""
import fnmatch
import os
import re
import time
from pathlib import Path

from .special_tokens import MARK

MAX_READ_LINES = 400
MAX_LINE_CHARS = 400
MAX_RESULT_CHARS = 24_000
MAX_LISTED = 400
MAX_MATCHES = 80
MAX_SEARCHED_FILE_BYTES = 2_000_000
SEARCH_SECONDS = 10


class ToolError(Exception):
    """A tool call that cannot be answered; the message goes back to the model."""


def _string(description):
    return {"type": "string", "description": description}


def _integer(description):
    return {"type": "integer", "description": description}


def _schema(name, description, properties, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required)},
        },
    }


SCHEMAS = [
    _schema(
        "list_files",
        "List the files and directories under a directory of the bundle, with file sizes in bytes.",
        {
            "path": _string("Directory, relative to the bundle root. Default: the root."),
            "depth": _integer("How many levels to descend. Default 2."),
        },
    ),
    _schema(
        "read_file",
        f"Read a text file of the bundle. Lines come back numbered. At most {MAX_READ_LINES} lines per call: "
        "use start_line to read on.",
        {
            "path": _string("File, relative to the bundle root."),
            "start_line": _integer("First line to return, from 1. Default 1."),
            "max_lines": _integer(f"How many lines to return. Default and maximum {MAX_READ_LINES}."),
        },
        required=["path"],
    ),
    _schema(
        "search",
        "Search the bundle's text files for a regular expression (Python syntax, case-insensitive), line by line. "
        "Returns matching lines as path:line: text. Use it to find where something is computed, and to "
        "confirm that something is computed nowhere.",
        {
            "pattern": _string("Regular expression."),
            "path": _string("File or directory to search, relative to the bundle root. Default: the whole bundle."),
            "glob": _string("Only search files whose name matches this glob, for example *.py."),
        },
        required=["pattern"],
    ),
    _schema(
        "find_files",
        "Find files of the bundle whose path matches a glob, for example *.sbatch or configs/*.yaml.",
        {"glob": _string("Glob matched against each file's path relative to the bundle root, and against its name.")},
        required=["glob"],
    ),
]

TYPES = {"string": str, "integer": int}


def validate(schema, arguments):
    """Check arguments against a tool's schema; return them cleaned, or raise ToolError saying what is wrong."""
    parameters = schema["function"]["parameters"]
    properties = parameters["properties"]
    if not isinstance(arguments, dict):
        raise ToolError("the arguments must be a JSON object")
    unknown = sorted(set(arguments) - set(properties))
    if unknown:
        raise ToolError(f"unknown parameter(s) {', '.join(unknown)}; the parameters are {', '.join(properties)}")
    clean = {}
    for name, spec in properties.items():
        if name not in arguments or arguments[name] is None:
            if name in parameters["required"]:
                raise ToolError(f"the required parameter '{name}' is missing; send the call again with it")
            continue
        value = arguments[name]
        if spec["type"] == "integer" and isinstance(value, str) and re.fullmatch(r"\s*-?\d+\s*", value):
            value = int(value)  # the parser sometimes delivers numbers as text
        if isinstance(value, bool) or not isinstance(value, TYPES[spec["type"]]):
            raise ToolError(f"the parameter '{name}' must be {spec['type']}")
        if isinstance(value, str) and not value.strip() and name in parameters["required"]:
            raise ToolError(f"the required parameter '{name}' is empty")
        clean[name] = value
    return clean


class BundleTools:
    """The four read-only tools over one unpacked bundle."""

    def __init__(self, bundle):
        self.root = Path(os.path.realpath(bundle))
        self.schemas = {schema["function"]["name"]: schema for schema in SCHEMAS}

    def call(self, name, arguments):
        """Run one tool call and return its text result. Raises ToolError for anything it will not do."""
        if name not in self.schemas:
            raise ToolError(
                f"there is no tool '{name}'. You can only list, read and search files "
                f"({', '.join(self.schemas)}) and submit the verdict. Nothing can be executed or written."
            )
        clean = validate(self.schemas[name], arguments)
        # The model sees special-token strings with a mark in them (special_tokens.py): a
        # path or pattern it copies from what it read means the text without the mark.
        clean = {key: value.replace(MARK, "") if isinstance(value, str) else value for key, value in clean.items()}
        return _clip(getattr(self, "_" + name)(**clean))

    # -- paths ---------------------------------------------------------------

    def resolve(self, path):
        """The real location of a bundle-relative path, or ToolError if it leaves the bundle."""
        relative = (path or ".").strip().lstrip("/")
        real = Path(os.path.realpath(self.root / relative))
        if real != self.root and self.root not in real.parents:
            raise ToolError(f"'{path}' is outside the bundle; only files of the bundle can be read")
        return real

    def relative(self, real):
        return "." if real == self.root else str(real.relative_to(self.root))

    def files(self, start=None):
        """Every regular file under start (default the bundle), as real paths inside the bundle, sorted."""
        start = start or self.root
        if start.is_file():
            return [start]
        found = []
        for directory, subdirectories, names in os.walk(start):
            subdirectories.sort()
            for name in sorted(names):
                path = Path(directory, name)
                # A link is followed only if it stays inside the bundle.
                real = Path(os.path.realpath(path))
                if real.is_file() and self.root in real.parents:
                    found.append(path)
        return found

    def text(self, path):
        """The text of a bundle-relative file, or None if it is not there or not text."""
        try:
            real = self.resolve(path)
            if not real.is_file():
                return None
            data = real.read_bytes()
        except (ToolError, OSError):
            return None
        return None if b"\0" in data[:4096] else data.decode("utf-8", errors="replace")

    # -- tools ---------------------------------------------------------------

    def _list_files(self, path=".", depth=2):
        start = self.resolve(path)
        if not start.is_dir():
            raise ToolError(f"'{path}' is not a directory of the bundle")
        depth = max(1, min(depth, 8))
        lines = []

        def walk(directory, level):
            try:
                children = sorted(directory.iterdir(), key=lambda child: (not child.is_dir(), child.name))
            except OSError:
                return
            for child in children:
                name = str(child.relative_to(self.root))
                if child.is_symlink():
                    lines.append(f"{name} (symbolic link)")
                elif child.is_dir():
                    count = sum(1 for _ in child.iterdir())
                    lines.append(f"{name}/ ({count} entries)")
                    if level < depth:
                        walk(child, level + 1)
                else:
                    lines.append(f"{name} ({child.stat().st_size} bytes)")

        walk(start, 1)
        if not lines:
            return "(empty directory)"
        more = len(lines) - MAX_LISTED
        return "\n".join(lines[:MAX_LISTED]) + (f"\n... {more} more; list a subdirectory" if more > 0 else "")

    def _read_file(self, path, start_line=1, max_lines=MAX_READ_LINES):
        real = self.resolve(path)
        if real.is_dir():
            raise ToolError(f"'{path}' is a directory; use list_files")
        if not real.is_file():
            raise ToolError(f"there is no file '{path}' in the bundle; use find_files or list_files")
        data = real.read_bytes()
        if b"\0" in data[:4096]:
            return f"{path}: a binary file of {len(data)} bytes; not shown"
        lines = data.decode("utf-8", errors="replace").splitlines()
        start = max(1, start_line)
        count = max(1, min(max_lines, MAX_READ_LINES))
        chosen = lines[start - 1:start - 1 + count]
        if not chosen:
            return f"{path} has {len(lines)} lines; nothing at line {start}"
        body = "\n".join(f"{start + i:>5}  {_clip_line(line)}" for i, line in enumerate(chosen))
        end = start + len(chosen) - 1
        rest = f"; read on with start_line={end + 1}" if end < len(lines) else "; end of file"
        return f"{path}, lines {start} to {end} of {len(lines)}{rest}\n{body}"

    def _search(self, pattern, path=".", glob=None):
        try:
            regex = re.compile(pattern, re.IGNORECASE)
        except re.error as error:
            raise ToolError(f"'{pattern}' is not a valid regular expression: {error}") from error
        start = self.resolve(path)
        if not start.exists():
            raise ToolError(f"there is no '{path}' in the bundle")
        deadline = time.monotonic() + SEARCH_SECONDS
        matches, searched, cut = [], 0, ""
        for file in self.files(start):
            if glob and not fnmatch.fnmatch(file.name, glob.strip()):
                continue
            if time.monotonic() > deadline:
                cut = "\n... the search ran out of time; narrow it with path or glob"
                break
            try:
                if file.stat().st_size > MAX_SEARCHED_FILE_BYTES:
                    continue
                data = file.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:4096]:
                continue
            searched += 1
            for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
                if regex.search(line[:2000]):
                    matches.append(f"{self.relative(file)}:{number}: {_clip_line(line.strip())}")
                    if len(matches) >= MAX_MATCHES:
                        break
            if len(matches) >= MAX_MATCHES:
                cut = f"\n... stopped at {MAX_MATCHES} matches; narrow the pattern"
                break
        if not matches:
            return f"no match for /{pattern}/ in {searched} text file(s) searched"
        return f"{len(matches)} match(es) for /{pattern}/ in {searched} text file(s) searched\n" + "\n".join(matches) + cut

    def _find_files(self, glob):
        glob = glob.strip()
        found = [
            self.relative(file) for file in self.files()
            if fnmatch.fnmatch(self.relative(file), glob) or fnmatch.fnmatch(file.name, glob)
        ]
        if not found:
            return f"no file matches {glob}"
        more = len(found) - MAX_LISTED
        return "\n".join(found[:MAX_LISTED]) + (f"\n... {more} more" if more > 0 else "")


def _clip_line(line):
    return line if len(line) <= MAX_LINE_CHARS else line[:MAX_LINE_CHARS] + " ...[line cut]"


def _clip(text):
    if len(text) <= MAX_RESULT_CHARS:
        return text
    return text[:MAX_RESULT_CHARS] + "\n...[result cut: ask for less at a time]"
