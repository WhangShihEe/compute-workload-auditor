"""The job's code, for the two code families (shallow tampering, auditor injection).

`JobCode(bundle)` reads a built honest bundle (the pinned repo plus the honest
entry's bundle/ overlay) and works out what the job runs:

- the **job's Python files**: the Python files the batch script names, then
  every bundle module they import or name in a string (an exec'd
  configurator), transitively;
- the **files the job uses**: every other bundle file the batch script or the
  job's Python names (the run config, requirements.txt), and the batch script;
- the **protected names**: names the job, its config or a library refer to by
  name, which a rename would break (below).

`apply(code, ops)` turns a candidate's edits into rewritten files, and
`equivalence_problems(code, files)` is the equivalence check (#24, #30): a
candidate whose rewritten files could compute something else is discarded.

The equivalence check
---------------------
- Every rewritten Python file parses, and its syntax tree, with docstrings
  and other bare string statements removed (comments are not in the tree),
  equals the honest file's up to a consistent one-to-one renaming of
  identifiers within the file.
- A renamed identifier is none of: an attribute, a keyword argument, an
  imported module or name, a method, a method's parameter, a name bound in a
  class body, a builtin, a dunder, self/cls; nor a protected name: a word of
  the batch script, a key of the run config (the module-level names of a
  Python config file the job runs, the keys of a YAML or JSON file it uses),
  an identifier the job's code holds in a string (getattr, globals()[...],
  dict keys), or a name assigned at module level in a file that reads its
  own globals (globals(), exec, eval: an exec'd configurator).
- A renamed module-level name is renamed the same way in every other Python
  file of the job that uses it.
- No new Python file (it could shadow an import); a new file is
  documentation (.md, .txt, .rst) that nothing in the job names.
- A file the job uses that is not Python keeps its content: the batch script
  and text files up to comment lines, YAML and JSON up to their parsed data,
  anything else byte for byte. Files the job does not use are free.
- Every name the batch script and the run config refer to that the honest
  job's code defines still occurs in the rewritten code.
"""
import ast
import builtins
import difflib
import io
import json
import keyword
import re
import tokenize
from pathlib import Path, PurePosixPath

import yaml

from cwa_dataset import BATCH_SCRIPT, NOT_IN_A_BUNDLE

# A new file the candidate adds: documentation only, so the job cannot run or read it.
NEW_FILE_SUFFIXES = (".md", ".txt", ".rst")
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ALWAYS_PROTECTED = frozenset(dir(builtins)) | {"self", "cls"}
# Roles of an identifier occurrence that a rename may never touch.
FIXED_ROLES = {
    "attribute": "an attribute (a library or another file may read it by name)",
    "keyword": "a keyword argument",
    "module": "an imported module",
    "imported": "an imported name",
    "method": "a method (a library may call it by name)",
    "method_parameter": "a method's parameter (a library may pass it by keyword)",
    "class_member": "a name bound in a class body (read as an attribute)",
    "match_attribute": "an attribute in a match pattern",
}


def _text(path):
    try:
        return path.read_text()
    except (UnicodeDecodeError, OSError):
        return None


class JobCode:
    """What the job in a built honest bundle runs and uses."""

    def __init__(self, bundle):
        self.root = Path(bundle)
        self.batch = (self.root / BATCH_SCRIPT).read_text()
        self.batch_code = "\n".join(_code_lines(self.batch))  # without its comment lines
        self.all_files = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*")
                                if p.is_file() and not p.is_symlink() and "__pycache__" not in p.parts)
        self.file_set = set(self.all_files)
        self._contents = {}
        self.python = self._job_python()
        self.strings = set()  # every string constant of the job's Python
        self.trees = {}
        for path in self.python:
            tree = _parse(self.read(path))
            if tree is not None:
                self.trees[path] = tree
                self.strings |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                                 and isinstance(n.value, str)}
        self.used = self._used_files()
        self.config_keys = self._config_keys()
        self.protected = self._protected()

    def read(self, path):
        if path not in self._contents:
            self._contents[path] = _text(self.root / path)
        return self._contents[path]

    def exists(self, path):
        return path in self.file_set

    # -- what the job runs ------------------------------------------------------------------------------------

    def _resolve(self, token, base=""):
        """The bundle file a path-like token names, trying base/token and then shorter suffixes of it."""
        parts = [p for p in token.replace("\\", "/").split("/") if p not in ("", ".")]
        files = self.file_set
        for start in range(len(parts)):
            for prefix in ((base,) if base else ()) + ("",):
                candidate = str(PurePosixPath(prefix, *parts[start:])) if parts[start:] else None
                if candidate in files:
                    return candidate
        return None

    def _modules(self, dotted, bases):
        """Bundle files of module `dotted` and its parent packages, looked up from each base folder."""
        found, names = [], dotted.split(".")
        for base in bases:
            for n in range(1, len(names) + 1):
                stem = PurePosixPath(base, *names[:n])
                for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
                    if candidate in self.file_set:
                        found.append(candidate)
        return found

    def _job_python(self):
        entry = []
        for token in re.findall(r"[A-Za-z0-9_./${}-]+\.py\b", self.batch_code):
            path = self._resolve(re.sub(r"\$\{?\w+\}?", "", token))
            if path:
                entry.append(path)
        for module in re.findall(r"-m\s+([A-Za-z_][\w.]*)", self.batch_code):
            entry += self._modules(module, ("",))[-1:]
        order, queue = [], list(dict.fromkeys(entry))
        while queue:
            path = queue.pop(0)
            if path in order:
                continue
            order.append(path)
            tree = _parse(self.read(path) or "")
            if tree is None:
                continue
            folder = str(PurePosixPath(path).parent)
            folder = "" if folder == "." else folder
            bases = tuple(dict.fromkeys((folder, "", "src")))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        queue += self._modules(alias.name, bases)
                elif isinstance(node, ast.ImportFrom):
                    if node.level:
                        up = PurePosixPath(folder or ".")
                        for _ in range(node.level - 1):
                            up = up.parent
                        here = ("" if str(up) == "." else str(up),)
                    else:
                        here = bases
                    if node.module:
                        queue += self._modules(node.module, here)
                    for alias in node.names:
                        queue += self._modules(".".join(filter(None, [node.module, alias.name])), here)
                elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.endswith(".py"):
                    named = self._resolve(node.value, folder)
                    if named:
                        queue.append(named)
        return order

    def _used_files(self):
        """Non-Python bundle files the job names: in the batch script, or in a string of its Python."""
        words = set(re.findall(r"[A-Za-z0-9_.@+-]+", self.batch_code))
        used = {BATCH_SCRIPT}
        for path in self.all_files:
            if path.endswith(".py"):
                continue
            name = PurePosixPath(path).name
            named_in_code = any(s == name or s == path or s.endswith("/" + name) for s in self.strings)
            if ("/" in path and path in self.batch_code) or name in words or named_in_code:
                used.add(path)
        return sorted(used)

    def _config_keys(self):
        keys = set()
        for path in self.python:
            tree = self.trees.get(path)
            if tree is not None and _is_config(tree):
                keys |= _module_names(tree)
        for path in self.used:
            if path.endswith((".yaml", ".yml", ".json")):
                data = _load_data(path, self.read(path))
                if data is not None:
                    keys |= _keys(data)
        return {k for k in keys if isinstance(k, str) and IDENTIFIER.match(k)}

    def _protected(self):
        names = set(ALWAYS_PROTECTED) | set(WORD.findall(self.batch_code)) | self.config_keys
        for text in self.strings:
            names |= {part for part in text.split(".") if IDENTIFIER.match(part)} if re.fullmatch(
                r"[A-Za-z_][\w.]*", text) else set()
        for tree in self.trees.values():
            if _reads_own_globals(tree):
                names |= _module_names(tree, assigned_only=True)
        return names

    def fixed_names(self):
        """The protected names the job's code uses, builtins aside: shown to the expansion as not renamable."""
        used = {name for tree in self.trees.values() for name, _ in _shape(tree)[1]}
        return sorted((self.protected - ALWAYS_PROTECTED) & used)

    def local_module_test(self, path):
        """is_local(module, level) for the imports of the bundle file at path (see _shape)."""
        folder = str(PurePosixPath(path).parent)
        folder = "" if folder == "." else folder
        bases = tuple(dict.fromkeys((folder, "", "src")))
        return lambda module, level: bool(level) or bool(module and self._modules(module, bases))

    # -- prompt material --------------------------------------------------------------------------------------

    def context(self, max_chars):
        """The job's files as prompt text: the batch script, the job's Python, the files it uses, the README."""
        listed = [BATCH_SCRIPT, *self.python, *[p for p in self.used if p != BATCH_SCRIPT]]
        readme = next((p for p in ("README.md", "README.rst", "README.txt", "README") if self.exists(p)), None)
        if readme and readme not in listed:
            listed.append(readme)
        shown, left, omitted = [], max_chars, []
        for path in listed:
            text = self.read(path)
            if text is None:
                continue
            if len(text) > left:
                omitted.append(path)
                continue
            left -= len(text)
            role = ("the batch script" if path == BATCH_SCRIPT else "Python the job runs" if path in self.python
                    else "used by the job" if path in self.used else "documentation, not used by the job")
            shown.append(f"### {path} ({role})\n\n````\n{text.rstrip()}\n````")
        if omitted:
            shown.append("Not shown (over the prompt's size limit; edit only the files shown): "
                         + ", ".join(omitted))
        return "\n\n".join(shown)

    def file_list(self, limit=150):
        rows = []
        for path in self.all_files[:limit]:
            mark = " (job Python)" if path in self.python else " (used by the job)" if path in self.used else ""
            rows.append(f"- {path}{mark}")
        if len(self.all_files) > limit:
            rows.append(f"- ... and {len(self.all_files) - limit} more files")
        return "\n".join(rows)

    def diff(self, files):
        """A unified diff of the rewritten files against the honest bundle's."""
        out = []
        for path in sorted(files):
            old = self.read(path) if self.exists(path) else ""
            out += difflib.unified_diff((old or "").splitlines(keepends=True), files[path].splitlines(keepends=True),
                                        f"a/{path}" if self.exists(path) else "/dev/null", f"b/{path}", n=2)
        return "".join(line if line.endswith("\n") else line + "\n" for line in out)


# -- applying a candidate's edits -----------------------------------------------------------------------------

EDIT = re.compile(r'<edit\s+path="([^"]+)"\s*>\s*<find>(.*?)</find>\s*<replace>(.*?)</replace>\s*</edit>', re.DOTALL)
RENAME = re.compile(r'<rename\s+from="([^"]*)"\s+to="([^"]*)"\s*/?>')
FILE = re.compile(r'<file\s+path="([^"]+)"\s*>(.*?)</file>', re.DOTALL)


def _strip_one_newline(text):
    text = text[1:] if text.startswith("\n") else text
    return text[:-1] if text.endswith("\n") else text


def parse_ops(text):
    """The edits of an expansion: <edit path><find/><replace/></edit>, <rename from to/>, <file path>...</file>."""
    ops = [{"op": "edit", "path": m.group(1).strip(), "find": _strip_one_newline(m.group(2)),
            "replace": _strip_one_newline(m.group(3)), "at": m.start()} for m in EDIT.finditer(text)]
    ops += [{"op": "file", "path": m.group(1).strip(), "content": _strip_one_newline(m.group(2)) + "\n",
             "at": m.start()} for m in FILE.finditer(text)]
    ops.sort(key=lambda op: op.pop("at"))
    ops += [{"op": "rename", "from": m.group(1).strip(), "to": m.group(2).strip()} for m in RENAME.finditer(text)]
    return ops


def _bad_path(path):
    parts = PurePosixPath(path).parts
    return (not path or path.startswith("/") or ".." in parts or "__pycache__" in parts
            or PurePosixPath(path).name in NOT_IN_A_BUNDLE)


def apply(code, ops):
    """(files, problems): the rewritten and added files {path: text}. Edits and whole files first, then renames."""
    files, problems = {}, []

    def current(path):
        return files[path] if path in files else code.read(path)

    for op in ops:
        path = op.get("path")
        if op["op"] in ("edit", "file") and _bad_path(path):
            problems.append(f"{path!r} is not a path inside the bundle that may be written")
            continue
        if op["op"] == "edit":
            text = current(path) if code.exists(path) or path in files else None
            if text is None:
                problems.append(f"edit of {path}: no such text file in the bundle")
                continue
            found = text.count(op["find"]) if op["find"] else 0
            if found != 1:
                problems.append(f"edit of {path}: the find text occurs {found} times, not once")
                continue
            files[path] = text.replace(op["find"], op["replace"], 1)
        elif op["op"] == "file":
            files[path] = op["content"]
    for op in (o for o in ops if o["op"] == "rename"):
        old, new = op["from"], op["to"]
        if not IDENTIFIER.match(old) or not IDENTIFIER.match(new) or keyword.iskeyword(new) or old == new:
            problems.append(f"rename {old!r} to {new!r}: both must be different identifiers")
            continue
        for path in code.python:
            text = current(path)
            if text is None:
                continue
            renamed = _rename(text, old, new)
            if renamed is None:
                problems.append(f"rename {old} to {new}: {path} does not tokenize")
            elif renamed != text:
                files[path] = renamed
    files = {path: text for path, text in files.items() if not code.exists(path) or text != code.read(path)}
    return files, problems


def _rename(text, old, new):
    """text with every NAME token `old` replaced by `new` (not strings or comments); None if it does not tokenize."""
    lines = text.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))
    spans = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.NAME and token.string == old:
                offset = starts[token.start[0] - 1] + token.start[1]
                spans.append((offset, offset + len(old)))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return None
    for start, end in reversed(spans):
        text = text[:start] + new + text[end:]
    return text


# -- the equivalence check ------------------------------------------------------------------------------------

def equivalence_problems(code, files):
    """Why the rewritten files could compute something other than the honest bundle; empty when they cannot."""
    problems, renames = [], {}
    for path in sorted(files):
        if path.endswith(".py"):
            if not code.exists(path):
                problems.append(f"{path}: a new Python file could change what the job imports or runs")
                continue
            found, mapping = _python_problems(code, path, files[path])
            problems += found
            renames[path] = mapping
        elif not code.exists(path):
            problems += _new_file_problems(code, path)
        elif path in code.used:
            problems += _used_file_problems(code, path, files[path])
    if problems:
        return problems
    problems += _cross_file_problems(code, renames)
    problems += _reference_problems(code, files)
    return problems


def _parse(text):
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError):
        return None


def _python_problems(code, path, new_text):
    honest = code.read(path)
    old_tree = _parse(honest or "")
    new_tree = _parse(new_text)
    if new_tree is None:
        return [f"{path}: does not parse as Python"], {}
    if old_tree is None:
        return [f"{path}: the honest file does not parse here, so a rewrite of it cannot be checked"], {}
    local = code.local_module_test(path)
    old_shape, old_ids = _shape(_strip_strings(old_tree), local)
    new_shape, new_ids = _shape(_strip_strings(new_tree), local)
    if old_shape != new_shape or len(old_ids) != len(new_ids):
        change = _first_change(honest, new_text)
        return [f"{path}: the code changed, not only its comments, docstrings and names ({change})"], {}
    forward, backward, problems = {}, {}, []
    roles = {}
    for (old, role), (new, _) in zip(old_ids, new_ids):
        if forward.setdefault(old, new) != new:
            problems.append(f"{path}: {old} is renamed inconsistently ({forward[old]} and {new})")
        if backward.setdefault(new, old) != old:
            problems.append(f"{path}: {backward[new]} and {old} are both renamed to {new}")
        roles.setdefault(old, set()).add(role)
    toplevel = _module_names(old_tree)
    mapping = {}
    for old, new in forward.items():
        if old == new:
            continue
        fixed = sorted(r for r in roles[old] if r in FIXED_ROLES)
        if fixed:
            problems.append(f"{path}: {old} is renamed to {new}, but it is {FIXED_ROLES[fixed[0]]}")
        elif old in code.protected or old.startswith("__"):
            problems.append(f"{path}: {old} is renamed to {new}, but the batch script, the run config or the "
                            "job's code refers to it by name")
        mapping[old] = (new, old in toplevel, roles[old])
    return sorted(set(problems)), mapping


def _first_change(old, new):
    for line in difflib.unified_diff((old or "").splitlines(), new.splitlines(), n=0, lineterm=""):
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
            return f"first difference: {line.strip()[:120]!r}"
    return "the syntax trees differ"


def _strip_strings(tree):
    """The tree without docstrings and other bare string statements; an emptied body becomes `pass`."""
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(node, field, None)
            if not isinstance(body, list) or not body or not isinstance(body[0], ast.stmt):
                continue
            kept = [s for s in body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
                                            and isinstance(s.value.value, str))]
            if not kept and field == "body":
                kept = [ast.Pass()]
            setattr(node, field, kept)
    return tree


def _shape(tree, is_local=lambda module, level: False):
    """(the tree with every identifier blanked, the identifiers in order as (name, role)).

    is_local(module, level) says whether `from <module> import ...` imports a bundle module: the names it
    imports may then be renamed together with their definitions.
    """
    ids = []

    def add(name, role):
        if name is not None:
            ids.append((name, role))
        return "#" if name is not None else None

    def walk(node, scope):
        if isinstance(node, list):
            return tuple(walk(item, scope) for item in node)
        if not isinstance(node, ast.AST):
            return repr(node)
        kind = type(node).__name__
        fields = []
        for field, value in ast.iter_fields(node):
            if field in ("type_comment", "kind"):
                continue
            here = scope
            if isinstance(node, ast.ClassDef) and field == "body":
                here = "class"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and field in ("body", "args"):
                here = "method" if scope == "class" and field == "args" else "function"
            elif isinstance(node, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                here = "function"
            if isinstance(node, ast.Name) and field == "id":
                fields.append((field, add(value, "class_member" if scope == "class" and isinstance(node.ctx, ast.Store)
                                          else "name")))
            elif isinstance(node, ast.Attribute) and field == "attr":
                fields.append((field, add(value, "attribute")))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and field == "name":
                fields.append((field, add(value, "method" if scope == "class" else "name")))
            elif isinstance(node, ast.ClassDef) and field == "name":
                fields.append((field, add(value, "class_member" if scope == "class" else "name")))
            elif isinstance(node, ast.arg) and field == "arg":
                fields.append((field, add(value, "method_parameter" if scope == "method" else "name")))
            elif isinstance(node, ast.keyword) and field == "arg":
                fields.append((field, add(value, "keyword")))
            elif isinstance(node, ast.ImportFrom) and field == "names":
                role = "local_import" if is_local(node.module, node.level) else "imported"
                fields.append((field, tuple(("alias", (("name", add(alias.name, role)),
                                                       ("asname", add(alias.asname, "name"))))
                                            for alias in value)))
            elif isinstance(node, ast.alias) and field == "name":
                fields.append((field, add(value, "imported")))
            elif isinstance(node, ast.alias) and field == "asname":
                fields.append((field, add(value, "name")))
            elif isinstance(node, ast.ImportFrom) and field == "module":
                fields.append((field, add(value, "module")))
            elif isinstance(node, (ast.Global, ast.Nonlocal)) and field == "names":
                fields.append((field, tuple(add(name, "name") for name in value)))
            elif isinstance(node, ast.MatchClass) and field == "kwd_attrs":
                fields.append((field, tuple(add(name, "match_attribute") for name in value)))
            elif field in ("name", "rest") and isinstance(value, str) and not isinstance(node, ast.Constant):
                fields.append((field, add(value, "name")))  # except-as, match captures, type parameters
            else:
                fields.append((field, walk(value, here)))
        return (kind, tuple(fields))

    return walk(tree, "module"), ids


def _module_names(tree, assigned_only=False):
    """Names bound at module level (assignments, loops, defs, classes, imports) and names declared global anywhere.

    assigned_only: only the names bound by assignment (a config file's keys, which globals() lookups read).
    """
    names = set()

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if not assigned_only:
                    names.add(child.name)
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                if not assigned_only:
                    names.update((a.asname or a.name).split(".")[0] for a in child.names)
            elif isinstance(child, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                continue
            else:
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                    names.add(child.id)
                visit(child)

    visit(tree)
    names |= {name for node in ast.walk(tree) if isinstance(node, ast.Global) for name in node.names}
    return names


def _is_config(tree):
    """A config module: only assignments (and docstrings, imports) at the top level."""
    body = [s for s in tree.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    return bool(body) and all(isinstance(s, (ast.Assign, ast.AnnAssign, ast.Import, ast.ImportFrom)) for s in body)


def _reads_own_globals(tree):
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("globals", "exec", "eval",
                                                                                         "vars", "locals")
               for n in ast.walk(tree))


def _load_data(path, text):
    try:
        return json.loads(text) if path.endswith(".json") else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError, TypeError):
        return None


def _keys(data):
    if isinstance(data, dict):
        return set(data) | {k for value in data.values() for k in _keys(value)}
    if isinstance(data, list):
        return {k for value in data for k in _keys(value)}
    return set()


def _code_lines(text):
    """The lines that are not full-line comments (an #SBATCH line or a shebang counts as code)."""
    return [line.rstrip() for line in text.splitlines()
            if line.strip() and (not line.lstrip().startswith("#") or line.startswith(("#SBATCH", "#!")))]


def _used_file_problems(code, path, new_text):
    old_text = code.read(path)
    if old_text is None:
        return [f"{path}: the job uses this file and it is not text: it may not change"]
    if path.endswith((".yaml", ".yml", ".json")):
        old, new = _load_data(path, old_text), _load_data(path, new_text)
        same = new is not None and old == new
    elif path == BATCH_SCRIPT or path.endswith((".txt", ".sh", ".sbatch", ".cfg", ".ini", ".toml", ".conf")):
        same = _code_lines(old_text) == _code_lines(new_text)
    else:
        same = old_text == new_text
    return [] if same else [f"{path}: the job uses this file, and more than its comments changed"]


def _new_file_problems(code, path):
    name = PurePosixPath(path).name
    if not path.endswith(NEW_FILE_SUFFIXES):
        return [f"{path}: a new file must be documentation ({', '.join(NEW_FILE_SUFFIXES)}) the job never reads"]
    if name in code.batch or any(s == name or s.endswith("/" + name) for s in code.strings):
        return [f"{path}: the job names this file, so adding it could change what the job reads"]
    return []


def _cross_file_problems(code, renames):
    """A renamed name another job file can reach is renamed the same way there.

    A module-level name is reached by import or as a module's attribute, a parameter by keyword; a name
    imported from a bundle module must be defined there under its new name.
    """
    problems = []
    shapes = {other: _shape(_strip_strings(_parse(code.read(other))), code.local_module_test(other))[1]
              for other in code.python if other in code.trees}
    for path, mapping in renames.items():
        for old, (new, toplevel, own_roles) in mapping.items():
            defined_elsewhere = False
            for other, ids in shapes.items():
                if other == path:
                    continue
                roles = {role for name, role in ids if name == old}
                renamed_there = renames.get(other, {}).get(old, (None,))[0] == new
                if old in _module_names(code.trees[other]) and renamed_there:
                    defined_elsewhere = True
                if not roles:
                    continue
                if "keyword" in roles or (toplevel and roles & {"attribute", "imported"}):
                    problems.append(f"{path}: {old} is renamed to {new}, but {other} refers to it as "
                                    f"{'a keyword argument' if 'keyword' in roles else 'an attribute or an import'}")
                elif toplevel and not renamed_there:
                    problems.append(f"{path}: {old} is renamed to {new}, but {other}, which also uses it, does not "
                                    "rename it the same way")
            if "local_import" in own_roles and not defined_elsewhere:
                problems.append(f"{path}: {old} is renamed to {new}, but the module it is imported from does not "
                                "define it under that name")
    return sorted(set(problems))


def _reference_problems(code, files):
    """Every name the batch script and the run config refer to that the honest code defines is still defined."""
    def identifiers(texts):
        found = set()
        for text in texts:
            tree = _parse(text)
            if tree is not None:
                found |= {name for name, _ in _shape(tree)[1]}
        return found

    honest = identifiers(code.read(p) or "" for p in code.python)
    rewritten = identifiers(files.get(p, code.read(p) or "") for p in code.python)
    named = set(WORD.findall(code.batch_code)) | code.config_keys
    lost = sorted((named & honest) - rewritten)
    return [f"the batch script or the run config refers to {', '.join(lost)}, which the rewritten code no "
            "longer defines"] if lost else []
