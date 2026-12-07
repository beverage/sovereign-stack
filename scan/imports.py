"""Resolve import statements to files in the same repository, or to a package in its lockfile.

Only what resolves to something that exists becomes an edge: a file on disk, a workspace package's
entry file, or a package the lockfile pins. Everything else (built-ins, generated modules, aliases
defined in a bundler config) is counted as unresolved and left out. Nothing is executed.
"""
from __future__ import annotations

import json
import posixpath
import re

from .seed import pypi_name

JS_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json", ".d.ts")
PLATFORMS = ("", ".native", ".ios", ".android", ".web")
JS_OUT_EXT = re.compile(r"\.(js|jsx|mjs|cjs)$")


def _strip_comments(text: str) -> str:
    """Drop // and /* */ comments outside strings (a glob like "**/*.ts" inside a string is not a comment)."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            i = text.find("\n", i) if "\n" in text[i:] else n
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def loads_lenient(text: str):
    """JSON with comments and trailing commas (tsconfig.json). Returns None if it still does not parse."""
    text = re.sub(r",(\s*[}\]])", r"\1", _strip_comments(text))
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    return []


def package_json_entries(text: str) -> tuple[str | None, list[str]]:
    """A package's name and the files it names as its entry points."""
    try:
        data = json.loads(text)
    except ValueError:
        return None, []
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        return None, []
    exports = data.get("exports")
    entries = _strings(exports.get(".", exports) if isinstance(exports, dict) else exports)
    entries += [data[k] for k in ("source", "types", "module", "main") if isinstance(data.get(k), str)]
    return data["name"], entries


def _js_file(base: str, files: set[str]) -> str | None:
    base = posixpath.normpath(base)
    if base.startswith(".."):
        return None
    if base in files:
        return base
    for stem in dict.fromkeys((base, JS_OUT_EXT.sub("", base))):  # `./x.js` in TypeScript means x.ts
        for tail in ("", "/index"):
            for platform in PLATFORMS:
                for ext in JS_EXT:
                    if (hit := f"{stem}{tail}{platform}{ext}") in files:
                        return hit
    return None


def _npm_name(spec: str) -> str | None:
    if spec.startswith((".", "/", "node:", "~", "#")):
        return None
    parts = spec.split("/")
    return "/".join(parts[:2]) if spec.startswith("@") and len(parts) > 1 else parts[0]


def _ancestors(directory: str):
    while True:
        yield directory
        if not directory:
            return
        directory = posixpath.dirname(directory)


def _resolve_js(file: str, spec: str, facts, files: set[str]) -> str | None:
    here = posixpath.dirname(file)
    if spec.startswith("."):
        return _js_file(posixpath.join(here, spec), files)
    for directory in _ancestors(here):  # the nearest tsconfig that maps this specifier
        cfg = facts.tsconfigs.get(directory)
        if not cfg:
            continue
        base = posixpath.join(directory, cfg["base"] or ".")
        for pattern, targets in cfg["paths"].items():
            if pattern.endswith("*") and spec.startswith(pattern[:-1]):
                rest = spec[len(pattern) - 1:]
            elif spec == pattern:
                rest = ""
            else:
                continue
            for target in targets:
                if isinstance(target, str) and (hit := _js_file(posixpath.join(base, target.replace("*", rest)), files)):
                    return hit
        if cfg["base"] is not None and (hit := _js_file(posixpath.join(base, spec), files)):
            return hit
    name = _npm_name(spec)
    if name in facts.workspaces:  # another package in the same repository
        ws = facts.workspaces[name]
        sub = spec[len(name):].lstrip("/")
        if sub:
            tries = [posixpath.join(ws["dir"], sub), posixpath.join(ws["dir"], "src", sub)]
        else:
            tries = [posixpath.join(ws["dir"], e) for e in ws["entries"]]
            tries += [posixpath.join(ws["dir"], e.replace("dist/", "src/")) for e in ws["entries"] if "dist/" in e]
            tries += [posixpath.join(ws["dir"], "src/index"), posixpath.join(ws["dir"], "index")]
        for candidate in tries:
            if hit := _js_file(candidate, files):
                return hit
    return None


def _py_module(path: str, files: set[str]) -> str | None:
    for candidate in (path + ".py", path + "/__init__.py"):
        if candidate in files:
            return candidate
    return None


def _resolve_py(file: str, level: int, module: str, names: list[str], files: set[str]) -> list[str]:
    parts = [p for p in module.split(".") if p]
    here = posixpath.dirname(file)
    if level:
        for _ in range(level - 1):
            here = posixpath.dirname(here)
        roots = [here]
    else:  # an absolute import: the module may sit beside any directory above the file, or under its src/
        roots = [r for d in _ancestors(here) for r in (d, posixpath.join(d, "src"))]
    for root in roots:
        base = posixpath.join(root, *parts)
        found = [t for n in names if (t := _py_module(posixpath.join(base, n), files))]  # `from a import submodule`
        if not found:
            for i in range(len(parts), 0, -1):
                if hit := _py_module(posixpath.join(root, *parts[:i]), files):
                    found = [hit]
                    break
        if found:
            return found
    return []


def _package_index(facts, eco: str) -> dict[str, list[tuple[str, str]]]:
    """name -> [(directory that declares it, or None, package key)]"""
    index: dict[str, list[tuple[str | None, str]]] = {}
    declared = {}
    for key, where, _dev in facts.packages.declared:
        declared.setdefault(key, set()).add(posixpath.dirname(where))
    for key, node in facts.packages.nodes.items():
        if node["eco"] == eco:
            for where in declared.get(key) or {None}:
                index.setdefault(node["name"], []).append((where, key))
    return index


def _package_key(name: str, file: str, index) -> str | None:
    """The version the file's own package declares; otherwise the only version in the lockfile."""
    options = index.get(name, [])
    for directory in _ancestors(posixpath.dirname(file)):
        for where, key in options:
            if where == directory:
                return key
    keys = {key for _, key in options}
    return keys.pop() if len(keys) == 1 else None


def resolve_imports(facts) -> None:
    files = set(facts.files)
    npm, pypi = _package_index(facts, "npm"), _package_index(facts, "pypi")
    file_edges: dict[tuple[str, str], int] = {}
    package_edges: dict[tuple[str, str], int] = {}
    for file, line, kind, spec in sorted(facts.imports, key=lambda i: (i[0], i[1])):
        if kind == "js":
            targets = [t] if (t := _resolve_js(file, spec, facts, files)) else []
            key = None if targets or not (name := _npm_name(spec)) else _package_key(name, file, npm)
        else:
            level, module, names = spec
            targets = _resolve_py(file, level, module, names, files)
            key = None if targets or level else _package_key(pypi_name(module.split(".")[0]), file, pypi)
        for target in targets:
            if target != file:
                file_edges.setdefault((file, target), line)
        if key:
            package_edges.setdefault((file, key), line)
        if not targets and not key:
            facts.unresolved_imports += 1
    facts.file_imports = [{"file": f, "target": t, "line": n} for (f, t), n in sorted(file_edges.items())]
    facts.package_imports = [{"file": f, "key": k, "line": n} for (f, k), n in sorted(package_edges.items())]
