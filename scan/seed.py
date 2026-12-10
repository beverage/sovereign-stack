"""The seed table: provider facts and recognition rules, read from seed/providers.toml."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

DEFAULT_SEED = Path(__file__).resolve().parent.parent / "seed" / "providers.toml"
HOP_TYPES = ("ROUTES_TO", "SERVES", "HOSTED_ON")
# A hostname's registry: made by the loader from the [[ending]] rows, never written as a [[hop]]. Kept apart from
# HOP_TYPES because it is not a route a request takes: a name under an ending resolves only while its registry runs.
NAMED_UNDER = "NAMED_UNDER"
KINDS = ("hosted", "self-hostable", "library", "model", "registry")  # registry: a domain ending's, made from [[ending]] rows


def ending_of(host: str) -> str | None:
    """The last label of a hostname or hostname glob, when it is a plain word: `api.mistral.ai` and `*.mistral.ai` give `ai`."""
    last = host.lower().rstrip(".").rsplit(".", 1)[-1]
    return last if "." in host and re.fullmatch(r"[a-z]{2,}", last) else None


def registry_name(ending: str) -> str:
    return f".{ending} registry"


@dataclass
class Service:
    name: str
    kind: str
    operator: str | None = None
    operator_role: str = "operator"
    interface: str | None = None
    open_source: bool | None = None
    deploy: bool = False
    cloud: str | None = None  # the cloud whose regions this service runs in, when it has regions
    tokens: tuple[str, ...] = ()
    hosts: tuple[str, ...] = ()
    mentions: tuple[re.Pattern, ...] = ()
    npm: tuple[str, ...] = ()
    pypi: tuple[str, ...] = ()
    py_modules: tuple[str, ...] = ()
    config_files: tuple[str, ...] = ()
    downloads: tuple[str, ...] = ()  # path fragments that mark an address on its hosts as a file to fetch, not an API
    region_set: str | None = None  # who decides where it runs: customer, provider or off-path (providers.toml)
    region_note: str | None = None


def _best(candidates: list[tuple[str, Service]]) -> Service | None:
    """Several globs can match (`@aws-sdk/*` and `@aws-sdk/client-bedrock-runtime`): the longest wins."""
    return max(candidates, key=lambda c: len(c[0]))[1] if candidates else None


def pypi_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass
class Cloud:
    """How a cloud's regions are recognised in a repository."""
    name: str
    region: re.Pattern
    settings: tuple[str, ...] = ()
    hosts: tuple[re.Pattern, ...] = ()
    config_key: str | None = None

    def region_in_host(self, host: str) -> str | None:
        for pattern in self.hosts:
            if (m := pattern.search(host)) and self.region.fullmatch(m.group(1)):
                return m.group(1)
        return None


@dataclass
class Seed:
    orgs: list[dict]
    acquisitions: list[dict]
    hops: list[dict]
    services: dict[str, Service] = field(default_factory=dict)
    clouds: dict[str, Cloud] = field(default_factory=dict)
    regions: list[dict] = field(default_factory=list)
    places: list[dict] = field(default_factory=list)
    questions: list[dict] = field(default_factory=list)  # what the people who wrote the seed could not find out
    endings: dict[str, dict] = field(default_factory=dict)  # by ending, without its dot
    names: list[dict] = field(default_factory=list)  # NAMED_UNDER hops: a hosted service to the registry of its hostnames' ending

    @classmethod
    def load(cls, path: Path = DEFAULT_SEED) -> "Seed":
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        seed = cls(orgs=data.get("org", []), acquisitions=data.get("acquisition", []), hops=data.get("hop", []))
        org_names = {o["name"] for o in seed.orgs}
        seed.places = data.get("place", [])
        seed.regions = data.get("region", [])
        for row in data.get("cloud", []):
            seed.clouds[row["name"]] = Cloud(
                name=row["name"], region=re.compile(row["region_pattern"]), settings=tuple(row.get("settings", ())),
                hosts=tuple(re.compile(h) for h in row.get("host_patterns", ())), config_key=row.get("config_key"),
            )
        place_names = {p["name"] for p in seed.places}
        for region in seed.regions:
            if region["cloud"] not in seed.clouds or region["place"] not in place_names:
                raise ValueError(f"bad region: {region}")
        for org in seed.orgs:
            for key in ("office", "eu_office", "default_office"):
                if org.get(key) and org[key] not in place_names:
                    raise ValueError(f"{org['name']}: {key} {org[key]!r} is not in the place table")
        for row in data.get("service", []):
            row = dict(row)
            row["mentions"] = tuple(re.compile(m, re.IGNORECASE) for m in row.get("mentions", []))
            for key in ("tokens", "hosts", "npm", "pypi", "py_modules", "config_files", "downloads"):
                row[key] = tuple(row.get(key, ()))
            svc = Service(**row)
            if svc.kind not in KINDS:
                raise ValueError(f"{svc.name}: kind must be one of {KINDS}, got {svc.kind!r}")
            if svc.region_set not in (None, "customer", "provider", "off-path"):
                raise ValueError(f"{svc.name}: region_set must be customer, provider or off-path, got {svc.region_set!r}")
            if svc.cloud and svc.cloud not in seed.clouds:
                raise ValueError(f"{svc.name}: cloud {svc.cloud!r} is not in the cloud table")
            if svc.operator and svc.operator not in org_names:
                raise ValueError(f"{svc.name}: operator {svc.operator!r} is not in the org table")
            seed.services[svc.name] = svc
        for hop in seed.hops:
            if hop["rel"] not in HOP_TYPES or hop["from"] not in seed.services or hop["to"] not in seed.services:
                raise ValueError(f"bad hop: {hop}")
        seed.questions = data.get("question", [])
        for q in seed.questions:
            if q.get("about_service", next(iter(seed.services))) not in seed.services or q.get("about_org", next(iter(org_names))) not in org_names \
                    or not (q.get("about_service") or q.get("about_org")) or not q.get("text"):
                raise ValueError(f"bad question: {q}")
        for acq in seed.acquisitions:
            if acq["org"] not in org_names or acq["by"] not in org_names:
                raise ValueError(f"bad acquisition: {acq}")
        seed._load_endings(data.get("ending", []), org_names)
        return seed

    def _load_endings(self, rows: list[dict], org_names: set[str]) -> None:
        """A service per ending, run by its manager, and a NAMED_UNDER hop to it from each hosted service that answers under it."""
        for row in rows:
            if row["manager"] not in org_names or not row.get("source") or row["name"] in self.endings:
                raise ValueError(f"bad ending: {row}")
            self.endings[row["name"]] = row
        services = list(self.services.values())
        for row in self.endings.values():
            self.services[registry_name(row["name"])] = Service(
                name=registry_name(row["name"]), kind="registry", operator=row["manager"], operator_role="registry manager")
        for svc in services:
            if svc.kind != "hosted":
                continue
            under: dict[str, list[str]] = {}
            for host in svc.hosts:
                if (ending := ending_of(host)) in self.endings:
                    under.setdefault(ending, []).append(host)
            for ending, hosts in sorted(under.items()):
                row = self.endings[ending]
                self.names.append({"from": svc.name, "rel": NAMED_UNDER, "to": registry_name(ending), "source": row["source"],
                                   "as_of": row["as_of"], "note": f"It answers at {', '.join(hosts)}: names under .{ending}."})

    def registry_of(self, host: str) -> str | None:
        """The registry service of a hostname's ending, when the seed has a row for it."""
        ending = ending_of(host)
        return registry_name(ending) if ending in self.endings else None

    # ---- recognition

    def by_host(self, host: str) -> Service | None:
        host = host.lower().rstrip(".")
        return _best([(g, s) for s in self.services.values() for g in s.hosts if fnmatchcase(host, g)])

    def by_npm(self, package: str) -> Service | None:
        return _best([(g, s) for s in self.services.values() for g in s.npm if fnmatchcase(package, g)])

    def by_pypi(self, package: str) -> Service | None:
        package = pypi_name(package)
        return _best([(g, s) for s in self.services.values() for g in s.pypi if package == g])

    def by_py_module(self, module: str) -> Service | None:
        return _best([(g, s) for s in self.services.values() for g in s.py_modules if module == g])

    def by_config_file(self, basename: str) -> Service | None:
        return _best([(g, s) for s in self.services.values() for g in s.config_files if fnmatchcase(basename, g)])

    def mentioned(self, text: str) -> list[Service]:
        """Services a piece of prose names, by phrase or by a hostname written in it."""
        found = {s.name: s for s in self.services.values() if any(m.search(text) for m in s.mentions)}
        for host in HOST_IN_TEXT.findall(text):
            svc = self.by_host(host)
            if svc:
                found[svc.name] = svc
        return list(found.values())

    def named_by_host(self, text: str) -> list[Service]:
        """Services a piece of prose names by a hostname only (stronger than a phrase)."""
        found = {svc.name: svc for host in HOST_IN_TEXT.findall(text) if (svc := self.by_host(host))}
        return list(found.values())

    def is_vendor_word(self, word: str) -> bool:
        return any(word in s.tokens for s in self.services.values())

    def by_name_tokens(self, var_name: str) -> tuple[set[str], set[str]]:
        """Services whose vendor word appears in a variable's name, and that vendor's other services.

        This never attributes on its own: it only narrows candidates that other evidence produced.
        """
        tokens = set(var_name.lower().split("_"))
        own = {s.name for s in self.services.values() if tokens & set(s.tokens)}
        operators = {self.services[n].operator for n in own} - {None}
        same_vendor = {s.name for s in self.services.values() if s.operator in operators} - own
        return own, same_vendor

    def downstream(self, name: str, depth: int = 3) -> set[str]:
        seen: set[str] = set()
        frontier = {name}
        for _ in range(depth):
            frontier = {h["to"] for h in self.hops if h["from"] in frontier} - seen
            seen |= frontier
        return seen


HOST_IN_TEXT = re.compile(r"\b((?:[a-z0-9-]+\.)+(?:[a-z]{2,}))\b", re.IGNORECASE)
