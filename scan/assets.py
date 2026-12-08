"""Assets: the things a repository depends on that run somewhere, one per place the repository names.

An asset is a hosted service the repository deploys to or calls. Where it runs is taken only from
what the repository writes down: a region in a deploy config, a region inside a hostname, or a region
code given to a cloud's region setting. With none of those the asset has no region, and says so.
"""
from __future__ import annotations

from .attribute import Attribution
from .repo import RepoFacts
from .seed import Seed

HOW_ORDER = {"config": 0, "host": 1, "setting": 2}
BASIS = {
    "config": "region set in the deploy config",
    "host": "region written in the hostname",
    "setting": "a region setting is given this value here; the value used when deployed is not in the repository",
}
CONFIDENCE = {"config": "high", "host": "high", "setting": "medium"}


def assets(facts: RepoFacts, uses: list[dict], attributions: list[Attribution], seed: Seed) -> list[dict]:
    def aside(file: str) -> bool:
        return file in facts.files and (facts.files[file]["test"] or facts.files[file]["probe"])

    regions = [r for r in facts.regions if not aside(r["file"])]
    out: dict[str, dict] = {}

    def add(service: str, kind: str, name: str | None, region: dict | None) -> None:
        code = region["code"] if region else None
        key = f"{facts.name}:{service}:{name or ''}:{code or '-'}"
        out.setdefault(key, {
            "key": key, "repo": facts.name, "service": service, "kind": kind, "name": name,
            "cloud": region["cloud"] if region else None, "code": code,
            "evidence": f"{region['file']}:{region['line']}" if region else None,
            "text": region["text"] if region else None,
            "basis": BASIS[region["how"]] if region else None,
            "confidence": CONFIDENCE[region["how"]] if region else None,
        })

    deployed: set[str] = set()
    for d in facts.deploys:
        deployed.add(d["service"])
        name = d.get("app") or d["evidence"].split(":")[0]
        found = [r for r in regions if r["how"] == "config" and r.get("config") == d["evidence"]]
        for region in found or [None]:
            add(d["service"], "deploy", name, region)

    used = sorted({u["service"] for u in uses if not aside(u["file"])
                   and u["service"] in seed.services and seed.services[u["service"]].kind == "hosted"})
    for service in used:
        cloud = seed.services[service].cloud
        same_cloud = {s for s in used if seed.services[s].cloud == cloud}
        found: dict[str, dict] = {}
        for region in sorted(regions, key=lambda r: (HOW_ORDER[r["how"]], r["file"] not in facts.code, r["file"], r["line"])):
            if not cloud or region["cloud"] != cloud:
                continue
            if region["how"] == "host" and region["service"] == service:
                found.setdefault(region["code"], region)
            elif region["how"] == "setting":
                # the setting belongs to the services it was attributed to; to all of that cloud's if to none
                named = {a.service for a in attributions if a.var == region["setting"]} & same_cloud
                if service in named or not named:
                    found.setdefault(region["code"], region)
        for region in found.values():
            add(service, "use", None, region)
        if not found and service not in deployed:
            add(service, "use", None, None)
    return list(out.values())
