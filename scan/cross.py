"""Links between scanned repositories: code in one calling an app that another one deploys.

The only evidence accepted is a hostname. A repository declares an app in its platform config
(`app = "name"` in a fly.toml), the platform serves that app at a known address (name.fly.dev),
and a file in another repository names that address, in code or as the documented value of a
connection setting it reads. Custom domains are not followed: nothing in a repository ties
them to an app.
"""
from __future__ import annotations

from .repo import RepoFacts
from .seed import HOST_IN_TEXT

ADDRESS_SETTINGS = ("_URL", "_URI", "_HOST", "_ENDPOINT")


def calls_edges(all_facts: list[RepoFacts]) -> list[dict]:
    """A file names the address of an app that exactly one other scanned repository declares."""
    return _links(all_facts)[0]


def called_apps(all_facts: list[RepoFacts]) -> list[dict]:
    """A file names the address of an app that no scanned repository declares. Same evidence; the far end is not known yet."""
    return _links(all_facts)[1]


def _links(all_facts: list[RepoFacts]) -> tuple[list[dict], list[dict]]:
    declared: dict[str, set[tuple[str, str]]] = {}
    for facts in all_facts:
        for app in facts.apps:
            declared.setdefault(app["app"], set()).add((facts.name, app["file"]))
    # An app name declared by two repositories does not say which one is behind the address.
    owner = {app: min(where) for app, where in declared.items() if len({repo for repo, _ in where}) == 1}

    def target(host: str) -> tuple[str, str, str] | None:
        app = host.removesuffix(".fly.dev")
        return (app, *owner[app]) if host.endswith(".fly.dev") and app in owner else None

    def undeclared(host: str) -> str | None:
        app = host.removesuffix(".fly.dev")
        return app if host.endswith(".fly.dev") and app and app not in declared else None

    edges: dict[tuple[str, str, str, str], dict] = {}
    loose: dict[tuple[str, str, str], dict] = {}

    def keep(repo: str, file: str, line: int, app: str, via: str, basis: str, confidence: str, alt_local: str | None) -> None:
        nobody = f"no scanned repository declares the Fly app {app}"
        loose.setdefault((repo, file, app), {
            "repo": repo, "file": file, "app": app, "key": f"fly:{app}", "host": f"{app}.fly.dev", "platform": "Fly.io", "via": via,
            "evidence": f"{file}:{line}", "basis": f"{basis}; {nobody}" if basis else nobody,
            "confidence": confidence, "alt_local": alt_local,
        })

    def add(repo: str, file: str, line: int, hit: tuple[str, str, str], via: str, basis: str, confidence: str, alt_local: str | None) -> None:
        app, target_repo, config = hit
        if target_repo == repo:
            return
        declares = f"{target_repo}/{config} declares the Fly app {app}"
        edges.setdefault((repo, file, target_repo, app), {
            "repo": repo, "file": file, "target": target_repo, "app": app, "via": via,
            "evidence": f"{file}:{line}", "basis": f"{basis}; {declares}" if basis else declares,
            "confidence": confidence, "alt_local": alt_local,
        })

    for facts in all_facts:
        for file, line, host in sorted(facts.host_refs):
            if hit := target(host):
                add(facts.name, file, line, hit, f"host {host}", "", "high", None)
            elif app := undeclared(host):
                keep(facts.name, file, line, app, f"host {host}", "", "high", None)
        readers: dict[str, list[tuple[str, int]]] = {}
        for file, line, name in sorted(facts.env_uses):
            readers.setdefault(name, []).append((file, line))
        for decl in facts.env_decls:
            if not decl.name.endswith(ADDRESS_SETTINGS):
                continue
            named = [(decl.value_host, "high", f"{decl.file}:{decl.line}: default value points at {decl.value_host}")] if decl.value_host else []
            named += [(h.lower(), "medium", f"{decl.file}:{n}: {text}") for n, text in decl.comments for h in HOST_IN_TEXT.findall(text)]
            alt_local = f"{decl.file}:{decl.line}: default value points at this machine" if decl.loopback else None
            for host, confidence, basis in named:
                if hit := target(host):
                    for file, line in readers.get(decl.name, []):
                        add(facts.name, file, line, hit, f"env {decl.name}", basis, confidence, alt_local)
                elif app := undeclared(host):
                    for file, line in readers.get(decl.name, []):
                        keep(facts.name, file, line, app, f"env {decl.name}", basis, confidence, alt_local)
    return (sorted(edges.values(), key=lambda e: (e["repo"], e["file"], e["target"], e["app"])),
            sorted(loose.values(), key=lambda e: (e["repo"], e["file"], e["app"])))
