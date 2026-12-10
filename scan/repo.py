"""Read one repository as data and collect raw evidence.

A scanned repo is untrusted: files are opened and parsed, never executed, imported or
installed, and symlinks are not followed. Real environment files (.env, .env.local, ...)
are never opened; only example files are, and only variable names, hostnames and the
comments around them are kept. Default values are not stored, with one exception: a cloud
region code given to a region setting (AWS_REGION=eu-west-3), kept only when it has that cloud's shape.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .imports import loads_lenient, package_json_entries, resolve_imports
from .packages import Packages, reader_for
from .seed import Seed

SKIP_DIRS = {"node_modules", "vendor", "dist", "build", "out", "coverage", "venv", "__pycache__", "Pods", "target"}
CODE_EXT = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py"}
MANIFESTS = {"package.json", "pyproject.toml"}
MAX_SOURCE_BYTES = 1_000_000
MAX_LOCK_BYTES = 30_000_000
LOOPBACK = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "host.docker.internal"}

ENV_EXAMPLE = re.compile(r"^\.?env(\.[\w-]+)*\.(example|sample|template|dist)$")
COMPOSE = re.compile(r"^(docker-)?compose[\w.-]*\.ya?ml$")
FLY_CONFIG = re.compile(r"^fly(\.[\w-]+)*\.toml$")
FLY_APP = re.compile(r"""^\s*app\s*=\s*["']([\w-]+)["']""", re.MULTILINE)
# Benchmarks, probes and spikes: scripts run by hand to measure or try something, kept apart from the
# product the way tests are. Recognised by path only, like tests; the links stay in the graph.
PROBE_PATH = re.compile(r"(^|/)(bench|benchmarks?|spikes?|probes?|[^/]+[-_]spike)/"
                        r"|(^|/)(probe|spike|bench)[-_.][^/]+$|[-_](probe|spike|bench)\.[a-z]+$")
# Fixtures and test data are part of the tests: a fixture can be a whole example project, and its providers are not
# the repository's own.
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|e2e|fixtures?|__fixtures__|testdata)/|\.(test|spec)\.[a-z]+$|(^|/)test_[^/]+\.py$|_test\.py$")

ASSIGN = re.compile(r"^\s*(#\s*)?(?:export\s+)?([A-Z][A-Z0-9_]{2,})=(.*)$")
VALUE_HOST = re.compile(r"://(?:[^@/\s]*@)?\[?([A-Za-z0-9.:-]+?)\]?(?::\d+)?(?:[/?#\s]|$)")
COMPOSE_ENV = re.compile(r"^\s+(?:-\s*)?([A-Z][A-Z0-9_]{2,})\s*[:=]")
URL_HOST = re.compile(r"\b(?:https?|wss?)://([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
# The same, with what follows the host (port, path, query), to tell a file to fetch from an address to call.
URL_REF = re.compile(r"""\b(?:https?|wss?)://([A-Za-z0-9.-]+\.[A-Za-z]{2,})([^\s"'`<>)\]]*)""")
# Model weights, datasets and archives: an address ending in one of these names a file, not an API.
ARTIFACT = re.compile(r"\.(bin|onnx|gguf|ggml|safetensors|pt|pth|ckpt|tflite|zip|tar|tgz|gz|bz2|xz|7z|whl|parquet|csv|pbf|wav|mp3)$", re.IGNORECASE)
LOOPBACK_IN_TEXT = re.compile(r"\b(localhost|127\.0\.0\.1)\b")
JS_IMPORT = re.compile(r"""(?:\bfrom\s+|\brequire\(\s*|\bimport\(\s*|^\s*import\s+)["']([^"'\s]+)["']""")
PY_IMPORT = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_]\w*)")
PY_FROM = re.compile(r"^\s*from\s+(\.*)([\w.]*)\s+import\s+(.*)$")
PY_PLAIN = re.compile(r"^\s*import\s+(.+)$")
# An allow-list of origins names who may call this code, not what this code calls.
ORIGIN_LIST = re.compile(r"(?i)\b(allow(ed)?_?origins?|cors_?origins?|trusted_?origins?)\b")
ENV_READ = re.compile(
    r"""(?:process\.env|import\.meta\.env)\.([A-Z][A-Z0-9_]{2,})"""
    r"""|(?:process\.env|environ)\s*\[\s*["']([A-Z][A-Z0-9_]{2,})["']"""
    r"""|(?:environ\.get|getenv)\(\s*["']([A-Z][A-Z0-9_]{2,})["']"""
)


def is_real_env_file(basename: str) -> bool:
    """True for files that may hold secrets. These are never opened."""
    return (basename == ".env" or basename.startswith(".env.") or basename.endswith(".env")) and not ENV_EXAMPLE.match(basename)


@dataclass
class Hit:
    """Evidence in code that a file talks to a service: a hostname or an SDK import."""
    file: str
    line: int
    service: str
    via: str
    mode: str = "call"  # "download": the evidence is the address of a file to fetch; "call": anything else
    why: str = "SDK import"


def fetch_mode(svc, rest: str) -> tuple[str, str]:
    """Whether an address on a service's host names a file to fetch or something to call, and why.

    Decided from the address alone: a path the seed table marks as that service's file route, or a
    path ending like a model, dataset or archive. When the fetch happens (install, build, or in a
    user's browser) is not known from this.
    """
    path = rest.split("?")[0].split("#")[0]
    for fragment in svc.downloads:
        if fragment in path + "/":
            return "download", f"the address is a file on {svc.name} (its {fragment} route)"
    if m := ARTIFACT.search(path.rstrip("/")):
        return "download", f"the address ends in .{m.group(1).lower()}, a file to fetch"
    return "call", "an address the code talks to"


@dataclass
class EnvDecl:
    """A variable named in an example env file or a compose file."""
    name: str
    file: str
    line: int
    value_host: str | None = None
    loopback: bool = False
    comments: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class RepoFacts:
    name: str
    commit: str | None = None
    url: str | None = None
    features: set[str] = field(default_factory=set)
    files: dict[str, dict] = field(default_factory=dict)  # rel -> {feature, test, probe}
    packages: Packages = field(default_factory=Packages)
    hits: list[Hit] = field(default_factory=list)
    env_decls: list[EnvDecl] = field(default_factory=list)
    env_uses: list[tuple[str, int, str]] = field(default_factory=list)  # (file, line, name)
    doc_lines: list[tuple[str, int, str]] = field(default_factory=list)  # (file, line, text)
    deploys: list[dict] = field(default_factory=list)
    unrecognised_hosts: Counter = field(default_factory=Counter)
    code: set[str] = field(default_factory=set)  # source files (a subset of `files`, which also holds data files)
    host_refs: list[tuple[str, int, str]] = field(default_factory=list)  # (file, line, host) for every host in code
    apps: list[dict] = field(default_factory=list)  # deployable apps this repo declares: {app, file, platform}
    # raw import statements: (file, line, "js", spec) or (file, line, "py", (level, module, names))
    imports: list[tuple] = field(default_factory=list)
    workspaces: dict[str, dict] = field(default_factory=dict)  # npm package name -> {dir, entries}
    tsconfigs: dict[str, dict] = field(default_factory=dict)  # dir -> {base, paths}
    # where something runs, as written: {cloud, code, file, line, how, text} plus `service` (a hostname
    # names it) or `setting` (a region setting is given a value on that line)
    regions: list[dict] = field(default_factory=list)
    file_imports: list[dict] = field(default_factory=list)  # {file, target, line}
    package_imports: list[dict] = field(default_factory=list)  # {file, key, line}
    unresolved_imports: int = 0


def walk(root: Path):
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(
            d for d in dirs
            if d not in SKIP_DIRS and not d.startswith(".") and not os.path.islink(os.path.join(directory, d))
        )
        for name in sorted(files):
            path = Path(directory) / name
            if path.is_symlink() or is_real_env_file(name):
                continue
            yield path


def marked_not_its_own(root: Path) -> list[str]:
    """The patterns the repository's own .gitattributes marks linguist-generated or linguist-vendored, as GitHub's
    language statistics read them: output a tool wrote, or a copy of someone else's code. They are not read, as
    vendor/ and dist/ are not."""
    patterns = []
    for line in (_read(root / ".gitattributes") or "").splitlines():
        parts = line.split()
        if parts and not parts[0].startswith("#") and any(
                a in ("linguist-generated", "linguist-vendored", "linguist-generated=true", "linguist-vendored=true") for a in parts[1:]):
            patterns.append(parts[0])
    return patterns


def is_marked(rel: str, patterns: list[str]) -> bool:
    """Whether a path matches one of those patterns: one with a slash from the root, one without by its name."""
    for pattern in patterns:
        if "/" in pattern.rstrip("/"):
            pattern = pattern.lstrip("/")
            if fnmatch.fnmatchcase(rel, pattern) or (pattern.endswith("/**") and rel.startswith(pattern[:-2])):
                return True
        elif fnmatch.fnmatchcase(rel.rsplit("/", 1)[-1], pattern):
            return True
    return False


def _read(path: Path, limit: int = MAX_SOURCE_BYTES) -> str | None:
    try:
        if path.stat().st_size > limit:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _clip(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith(("//", "#", "*", "/*"))


def _git_identity(root: Path) -> tuple[str | None, str | None]:
    """HEAD commit and origin URL, read from .git files directly (git itself is not run on a scanned repo)."""
    git = root / ".git"
    commit = url = None
    try:
        head = (git / "HEAD").read_text().strip()
        if head.startswith("ref: "):
            ref = head[5:]
            ref_file = git / ref
            if ref_file.is_file():
                commit = ref_file.read_text().strip()
            else:
                for line in (git / "packed-refs").read_text().splitlines():
                    if line.endswith(" " + ref):
                        commit = line.split()[0]
        else:
            commit = head
        m = re.search(r'\[remote "origin"\][^\[]*?url\s*=\s*(\S+)', (git / "config").read_text())
        if m:
            url = re.sub(r"://[^@/]+@", "://", m.group(1)).removesuffix(".git")  # drop any credentials
    except OSError:
        pass
    return (commit[:12] if commit else None), url


def _feature_of(rel: str, manifest_dirs: set[str]) -> str:
    """The nearest directory above the file that declares a package (a workspace or an app)."""
    parts = rel.split("/")[:-1]
    while parts:
        if "/".join(parts) in manifest_dirs:
            return "/".join(parts)
        parts.pop()
    return "(root)"


def _region_settings(line: str, rel: str, number: int, facts: RepoFacts, seed: Seed) -> None:
    """A line that names a cloud's region setting and carries a value shaped like that cloud's regions.

    Only the region code is kept, and only when it has that shape: no other default value is stored.
    """
    for cloud in seed.clouds.values():
        for setting in cloud.settings:
            at = line.find(setting)
            if at < 0 or (at and (line[at - 1].isalnum() or line[at - 1] == "_")):
                continue
            rest = line[at + len(setting):]
            if rest[:1].isalnum() or rest[:1] == "_":
                continue
            if m := re.search(r"(?<![A-Za-z0-9-])(" + cloud.region.pattern + r")(?![A-Za-z0-9-])", rest):
                facts.regions.append({"cloud": cloud.name, "code": m.group(1), "file": rel, "line": number,
                                      "how": "setting", "setting": setting, "text": _clip(line.strip(), 160)})


def _read_env_example(text: str, rel: str, facts: RepoFacts, seed: Seed) -> None:
    run: list[tuple[int, str]] = []
    after_assignment = False
    for number, line in enumerate(text.splitlines(), 1):
        _region_settings(line, rel, number, facts, seed)
        if not line.strip():
            run, after_assignment = [], False
            continue
        m = ASSIGN.match(line)
        if m:
            host = VALUE_HOST.search(m.group(3))
            host = host.group(1).lower() if host else None
            facts.env_decls.append(EnvDecl(
                name=m.group(2), file=rel, line=number, comments=list(run),
                value_host=host if host and host not in LOOPBACK else None,
                loopback=bool(host and host in LOOPBACK),
            ))
            after_assignment = True
        elif line.lstrip().startswith("#"):
            if after_assignment:  # a new comment after an assignment starts a new block
                run, after_assignment = [], False
            run.append((number, _clip(line.lstrip("# \t"))))


def _read_compose(text: str, rel: str, facts: RepoFacts, seed: Seed) -> None:
    for number, line in enumerate(text.splitlines(), 1):
        _region_settings(line, rel, number, facts, seed)
        if line.lstrip().startswith("#"):
            comment = _clip(line.lstrip("# \t"))
            facts.doc_lines.append((rel, number, comment))
            for svc in seed.mentioned(comment):
                if svc.deploy:
                    facts.deploys.append({"service": svc.name, "evidence": f"{rel}:{number}: {comment}", "confidence": "medium", "detail": None})
        elif m := COMPOSE_ENV.match(line):
            facts.env_decls.append(EnvDecl(name=m.group(1), file=rel, line=number))


def _read_config(path: Path, rel: str, svc_name: str, facts: RepoFacts, seed: Seed) -> None:
    detail, app, text = None, None, _read(path) or ""
    cloud = seed.clouds.get(seed.services[svc_name].cloud or "")
    found: list[tuple[str, int]] = []  # (region code, line)
    if FLY_CONFIG.match(path.name):
        if m := FLY_APP.search(text):
            app = m.group(1)
            detail = f"app: {app}"
            facts.apps.append({"app": app, "file": rel, "platform": svc_name})
    if path.name == "vercel.json":
        try:
            regions = json.loads(text or "{}").get("regions")
            detail = f"regions: {', '.join(regions)}" if regions else None
        except (ValueError, AttributeError, TypeError):
            pass
    if cloud and cloud.config_key:
        # the key and, on the same line, one or more values shaped like this cloud's regions
        key = re.compile(r"""^\s*["']?""" + re.escape(cloud.config_key) + r"""["']?\s*[:=](.*)$""")
        for number, line in enumerate(text.splitlines(), 1):
            if m := key.match(line):
                found += [(code, number) for code in re.findall(r"""["'](""" + cloud.region.pattern + r""")["']""", m.group(1))]
    for code, number in found:
        facts.regions.append({"cloud": cloud.name, "code": code, "file": rel, "line": number, "how": "config",
                              "service": svc_name, "config": rel, "text": f"{cloud.config_key} = {code}"})
    facts.deploys.append({"service": svc_name, "evidence": rel, "confidence": "high", "detail": detail, "app": app})


def _npm_package(spec: str) -> str | None:
    if spec.startswith((".", "/", "node:", "~", "#")):
        return None
    parts = spec.split("/")
    return "/".join(parts[:2]) if spec.startswith("@") and len(parts) > 1 else parts[0]


def _read_code(text: str, rel: str, suffix: str, facts: RepoFacts, seed: Seed, names: set[str]) -> None:
    in_origin_list = False
    for number, line in enumerate(text.splitlines(), 1):
        for m in ENV_READ.finditer(line):
            names.add(m.group(1) or m.group(2) or m.group(3))
        if _is_comment(line):
            continue
        if suffix != ".json":
            _region_settings(line, rel, number, facts, seed)
        in_origin_list = in_origin_list or bool(ORIGIN_LIST.search(line))
        closes_list = in_origin_list and ("]" in line or "}" in line)
        for host, rest in () if in_origin_list else URL_REF.findall(line):
            host = host.lower()
            if host in LOOPBACK:
                continue
            facts.host_refs.append((rel, number, host))
            svc = seed.by_host(host)
            if svc:
                facts.hits.append(Hit(rel, number, svc.name, f"host {host}", *fetch_mode(svc, rest)))
                if svc.cloud and (code := seed.clouds[svc.cloud].region_in_host(host)):
                    facts.regions.append({"cloud": svc.cloud, "code": code, "file": rel, "line": number, "how": "host",
                                          "service": svc.name, "text": host})
            else:
                facts.unrecognised_hosts[host] += 1
        if suffix == ".py":
            if m := PY_IMPORT.match(line):
                if svc := seed.by_py_module(m.group(1)):
                    facts.hits.append(Hit(rel, number, svc.name, f"import {m.group(1)}"))
            if m := PY_FROM.match(line):
                imported = [n.split(" as ")[0].strip(" ()\\") for n in m.group(3).split("#")[0].split(",")]
                facts.imports.append((rel, number, "py", (len(m.group(1)), m.group(2), [n for n in imported if n.isidentifier()])))
            elif m := PY_PLAIN.match(line):
                for module in m.group(1).split("#")[0].split(","):
                    module = module.split(" as ")[0].strip()
                    if re.fullmatch(r"[\w.]+", module):
                        facts.imports.append((rel, number, "py", (0, module, [])))
        elif suffix != ".json":
            for spec in JS_IMPORT.findall(line):
                facts.imports.append((rel, number, "js", spec))
                package = _npm_package(spec)
                if package and (svc := seed.by_npm(package)):
                    facts.hits.append(Hit(rel, number, svc.name, f"import {package}"))
        if closes_list:
            in_origin_list = False


def scan_repo(root: Path, seed: Seed) -> RepoFacts:
    root = root.resolve()
    facts = RepoFacts(name=root.name)
    facts.commit, facts.url = _git_identity(root)

    not_its_own = marked_not_its_own(root)
    paths = [(p, rel) for p in walk(root) if not is_marked(rel := p.relative_to(root).as_posix(), not_its_own)]
    manifest_dirs = {
        str(Path(rel).parent) for p, rel in paths
        if p.name in MANIFESTS or reader_for(p.name) is not None
    } - {"."}
    facts.features = {"(root)"} | manifest_dirs

    sources: dict[str, str] = {}
    names: set[str] = set()
    for path, rel in paths:
        base, suffix = path.name, path.suffix
        if reader := reader_for(base):
            if path.stat().st_size <= MAX_LOCK_BYTES:
                reader(path, rel, facts.packages)
        if ENV_EXAMPLE.match(base):
            if (text := _read(path)) is not None:
                _read_env_example(text, rel, facts, seed)
        elif COMPOSE.match(base):
            if (text := _read(path)) is not None:
                _read_compose(text, rel, facts, seed)
        elif base == "README.md":
            if (text := _read(path)) is not None:
                facts.doc_lines += [(rel, n, _clip(line)) for n, line in enumerate(text.splitlines(), 1) if line.strip()]
        if svc := seed.by_config_file(base):
            _read_config(path, rel, svc.name, facts, seed)
        if base == "package.json" and (text := _read(path)) is not None:
            name, entries = package_json_entries(text)
            if name:
                facts.workspaces[name] = {"dir": str(Path(rel).parent).removeprefix("."), "entries": entries}
        elif (base.startswith("tsconfig") or base == "jsconfig.json") and suffix == ".json" and (text := _read(path)) is not None:
            options = (loads_lenient(text) or {}).get("compilerOptions") or {}
            if isinstance(options, dict) and (options.get("paths") or options.get("baseUrl")):
                where = str(Path(rel).parent).removeprefix(".")
                cfg = facts.tsconfigs.setdefault(where, {"base": None, "paths": {}})
                cfg["base"] = cfg["base"] or options.get("baseUrl")
                cfg["paths"].update({k: v for k, v in (options.get("paths") or {}).items() if isinstance(v, list)})
        is_data = suffix == ".json" and base not in {"package.json", "package-lock.json", "app.json"} and not base.startswith("tsconfig")
        if suffix in CODE_EXT or is_data:
            if (text := _read(path)) is not None:
                facts.files[rel] = {"feature": _feature_of(rel, manifest_dirs), "test": bool(TEST_PATH.search(rel)),
                                    "probe": bool(PROBE_PATH.search(rel))}
                _read_code(text, rel, suffix, facts, seed, names)
                if suffix in CODE_EXT:
                    sources[rel] = text
                    facts.code.add(rel)

    # Where each known variable is read: `.NAME` (process.env.NAME, env.NAME) or a quoted "NAME".
    names |= {d.name for d in facts.env_decls}
    if names:
        reads = re.compile(r"""(?:\.|["'])(""" + "|".join(sorted(names, key=len, reverse=True)) + r""")\b""")
        for rel, text in sources.items():
            seen: set[str] = set()
            for number, line in enumerate(text.splitlines(), 1):
                if _is_comment(line):
                    continue
                for name in reads.findall(line):
                    if name not in seen:
                        seen.add(name)
                        facts.env_uses.append((rel, number, name))
    resolve_imports(facts)
    return facts
