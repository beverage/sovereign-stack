"""The part of a scan that reads repositories into an open store. Shared by `python -m scan` and `python -m lead`."""
from __future__ import annotations

from pathlib import Path

from .assets import assets as find_assets
from .attribute import UNKNOWN, attribute_env, uses_edges
from .cross import called_apps, calls_edges
from .load import load_assets, load_called_apps, load_calls, load_repo
from .repo import PROBE_PATH, RepoFacts, scan_repo
from .seed import Seed


def quiet(*_args, **_kwargs) -> None:
    pass


def load_repos(conn, seed: Seed, roots: list[Path], say=print, verbose: bool = False) -> list[RepoFacts]:
    """Read each repository, in the order given, into the store. Returns what was read, for the links between them."""
    scanned = []
    known: dict[str, str] = {}  # provider -> the repository that first needed it
    for root in roots:
        facts = scan_repo(root, seed)
        scanned.append(facts)
        attributions, notes = attribute_env(facts, seed)
        uses = uses_edges(facts, attributions, seed)
        load_repo(conn, facts, uses, seed)
        found = find_assets(facts, uses, attributions, seed)
        load_assets(conn, found)
        hosted = {u["service"] for u in uses if u["service"] != UNKNOWN and seed.services[u["service"]].kind == "hosted"}
        say(f"\n{facts.name} @ {facts.commit}")
        say(f"  packages {len(facts.packages.nodes)}, dependency edges {len(facts.packages.depends)}, "
              f"declared {len(facts.packages.declared)}, features {len(facts.features)}")
        say(f"  source files {len(facts.code)}; imports resolved to {len(facts.file_imports)} files and "
              f"{len(facts.package_imports)} packages, {facts.unresolved_imports} left out (built-ins, assets, unknown)")
        say(f"  uses {len(uses)} edges from {len({u['file'] for u in uses})} files; hosted services: {', '.join(sorted(hosted)) or 'none'}")
        if facts.deploys:
            say("  deploys to: " + "; ".join(f"{d['service']} ({d['evidence'].split(': ')[0]})" for d in facts.deploys))
        # Provider facts are looked up once and kept: what this repository needs that an earlier one already brought in.
        counted = {u["service"] for u in uses if u["service"] in hosted
                   and not facts.files[u["file"]]["test"] and not facts.files[u["file"]]["probe"]}
        providers = sorted(counted | {d["service"] for d in facts.deploys})
        new = [s for s in providers if s not in known]
        known.update({s: facts.name for s in new})
        conn.execute("MATCH (r:Repo {name: $name}) SET r.scan_order = $order, r.providers = $providers, r.providers_new = $new",
                     {"name": facts.name, "order": len(scanned), "providers": providers, "new": new})
        conn.execute("UNWIND $new AS n MATCH (s:Service {name: n}) SET s.first_needed_by = $repo", {"new": new, "repo": facts.name})
        say(f"  memory: {len(providers)} providers, {len(providers) - len(new)} already known from earlier repositories, "
              f"{len(new)} new" + (": " + ", ".join(new) if new else ""))
        located = sorted({f"{a['service']} in {a['code']} ({a['evidence']})" for a in found if a["code"]})
        say(f"  assets {len(found)}, {len(located)} with a region written down" + (": " + "; ".join(located) if located else ""))
        unknown = sorted({a.var for a in attributions if a.service == UNKNOWN})
        if unknown:
            say(f"  unknown, nobody evidenced behind: {', '.join(unknown)}")
        for note in notes:
            say(f"  undecided: {note}")
        if verbose:
            for a in attributions:
                if a.service != UNKNOWN:
                    local = f"  [local alternative: {a.alt_local}]" if a.alt_local else ""
                    say(f"    {a.var} -> {a.service} ({a.confidence}): {a.basis}{local}")
            if facts.unrecognised_hosts:
                say("    hostnames in code not in the seed table: " + ", ".join(sorted(facts.unrecognised_hosts)))
    return scanned


def load_links(conn, scanned: list[RepoFacts], say=print) -> tuple[list[dict], list[dict]]:
    """Calls between the repositories read, and the apps they name that none of them deploys. Runs after every repository is loaded."""
    calls = calls_edges(scanned)
    load_calls(conn, calls)
    if calls:
        say("\ncalls between repositories (a file names the address of an app another repository deploys):")
        pairs: dict[tuple[str, str, str], set[str]] = {}
        for c in calls:
            pairs.setdefault((c["repo"], c["target"], c["app"]), set()).add(c["file"])
        for (repo, target, app), files in sorted(pairs.items()):
            aside = sum(1 for f in files if PROBE_PATH.search(f))
            note = f", {aside} of them benchmark or spike scripts (set aside in the queries)" if aside else ""
            say(f"  {repo} -> {target} (app {app}): {len(files)} files{note}")
    loose = called_apps(scanned)
    load_called_apps(conn, loose)
    if loose:
        say("\napps that are named and that no scanned repository deploys (kept as called apps, with the files that name them):")
        named: dict[str, set[tuple[str, str]]] = {}
        for c in loose:
            named.setdefault(c["app"], set()).add((c["repo"], c["file"]))
        for app, where in sorted(named.items()):
            say(f"  {app}: named by {len(where)} files in {', '.join(sorted({r for r, _ in where}))}")
    return calls, loose
