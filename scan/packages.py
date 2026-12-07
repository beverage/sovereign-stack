"""Read dependency trees from lockfiles. Files are parsed as data; nothing is installed or run.

package-lock.json (v2/v3) and uv.lock carry the full transitive tree. requirements.txt
carries only what was declared, so its packages are marked unlocked.
"""
from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .seed import pypi_name


@dataclass
class Packages:
    # key -> {eco, name, version, locked}
    nodes: dict[str, dict] = field(default_factory=dict)
    # (from_key, to_key)
    depends: set[tuple[str, str]] = field(default_factory=set)
    # (package_key, declared_in, dev)
    declared: set[tuple[str, str, bool]] = field(default_factory=set)

    def add(self, eco: str, name: str, version: str, locked: bool = True) -> str:
        key = f"{eco}:{name}@{version}"
        self.nodes.setdefault(key, {"key": key, "eco": eco, "name": name, "version": version, "locked": locked})
        return key


def read_package_lock(path: Path, rel: str, out: Packages) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    entries: dict[str, dict] = data.get("packages") or {}
    if not entries:
        return  # lockfileVersion 1 has no `packages` map; not handled yet

    def name_of(key: str, meta: dict) -> str:
        return meta.get("name") or key.rsplit("node_modules/", 1)[-1]

    def resolve(owner: str, dep: str) -> str | None:
        """Node's lookup: the nearest node_modules going up from the owner."""
        base = owner
        while True:
            candidate = (base + "/" if base else "") + "node_modules/" + dep
            if candidate in entries:
                return candidate
            if not base:
                return None
            cut = base.rfind("/node_modules/")
            base = base[:cut] if cut >= 0 else ""

    keys: dict[str, str] = {}
    for key, meta in entries.items():
        if "node_modules/" in key and not meta.get("link") and meta.get("version"):
            keys[key] = out.add("npm", name_of(key, meta), meta["version"])

    for key, meta in entries.items():
        if meta.get("link"):
            continue
        is_workspace = "node_modules/" not in key  # "" is the root, "apps/web" a workspace
        groups = [("dependencies", False), ("optionalDependencies", False)]
        if is_workspace:
            groups.append(("devDependencies", True))
        for group, dev in groups:
            for dep in meta.get(group) or {}:
                target = keys.get(resolve(key, dep) or "")
                if not target:
                    continue  # a workspace link, or an optional package not installed
                if is_workspace:
                    declared_in = str(Path(rel).parent / key / "package.json") if key else str(Path(rel).parent / "package.json")
                    out.declared.add((target, declared_in.removeprefix("./"), dev))
                else:
                    out.depends.add((keys[key], target))


def read_uv_lock(path: Path, rel: str, out: Packages) -> None:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    packages = data.get("package", [])
    is_project = lambda p: bool({"virtual", "editable"} & set(p.get("source", {})))  # noqa: E731
    by_name: dict[str, list[dict]] = {}
    for p in packages:
        by_name.setdefault(p["name"], []).append(p)

    def key_for(dep: dict) -> str | None:
        matches = by_name.get(dep["name"], [])
        if dep.get("version"):
            matches = [m for m in matches if m.get("version") == dep["version"]]
        if not matches or is_project(matches[0]):
            return None
        return out.add("pypi", pypi_name(matches[0]["name"]), matches[0].get("version", "?"))

    declared_in = str(Path(rel).parent / "pyproject.toml").removeprefix("./")
    for p in packages:
        if is_project(p):
            groups = [(p.get("dependencies", []), False)]
            groups += [(deps, True) for deps in (p.get("dev-dependencies") or {}).values()]
            groups += [(deps, False) for deps in (p.get("optional-dependencies") or {}).values()]
            for deps, dev in groups:
                for dep in deps:
                    if target := key_for(dep):
                        out.declared.add((target, declared_in, dev))
            continue
        source = out.add("pypi", pypi_name(p["name"]), p.get("version", "?"))
        for dep in p.get("dependencies", []):
            if target := key_for(dep):
                out.depends.add((source, target))


REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*([^#;]*)")


def read_requirements(path: Path, rel: str, out: Packages) -> None:
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip() or line.lstrip().startswith(("#", "-")):
            continue
        m = REQUIREMENT.match(line)
        if m:
            spec = m.group(2).strip().replace(" ", "") or "any"
            pinned = spec.removeprefix("==") if spec.startswith("==") else None
            key = out.add("pypi", pypi_name(m.group(1)), pinned or f"unlocked({spec})", locked=False)
            out.declared.add((key, rel, False))


READERS = {"package-lock.json": read_package_lock, "uv.lock": read_uv_lock}


def reader_for(basename: str):
    if basename in READERS:
        return READERS[basename]
    if re.fullmatch(r"requirements[\w.-]*\.txt", basename):
        return read_requirements
    return None
