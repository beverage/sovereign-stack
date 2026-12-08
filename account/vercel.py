"""Read named projects of a Vercel team through the `vercel` command line, read-only.

Only GET requests to the listings below are ever made, through `vercel api`, with the login the CLI
already holds. Nothing here logs in, links, pulls or deploys, and the command is run from an empty
folder, never from a repository. A project is read only when something named leads to it: a domain, a
project name, or a GitHub repository. The team's project list is never read.

What is kept for a project: its name, the repository and branch it builds from, its domains, its
default function region, whether it is paused, the names of the settings set for production, and the
date, state, commit and regions of its latest production deployment. What is dropped: every id, the
values of settings (the project listing returns them: encrypted for most, in plain text for settings
of type "plain"), email addresses, people's names, commit messages, deployment addresses and aliases
(they embed the team's name), and everything else the listings return. The team is kept as a short
hash of its id, which says only that two reads were of the same team.

What was run, on 8 December 2026 with vercel CLI 64.2.0: every listing below, by domain
(afterflow.stream), by project name (edth-hackathon) and by repository (beverage/par-hack-game, which
has a linked project, and beverage/edth-hackathon, which has none).
What was not run: a team other than the CLI's current one (there is no --scope here), a project
linked to GitLab or Bitbucket (its repository stays unknown), a listing longer than one page, and a
run in which nothing named is found (no snapshot is written then, because the team is not known).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import shutil
import subprocess
import tempfile

READS = re.compile(r"^/(v1/domains/[a-z0-9.-]+/project-domains"
                   r"|v10/projects\?repoUrl=https://github\.com/[\w.-]+/[\w.-]+"
                   r"|v9/projects/[\w.-]+(/domains)?"
                   r"|v13/deployments/dpl_\w+)$")
REPO = re.compile(r"^[\w.-]+/[\w.-]+$")


def api(path: str, cwd: str):
    """One GET through the CLI's API passthrough. An answer that is an error comes back as {"error": …}."""
    if not READS.match(path):
        raise SystemExit(f"refusing to request {path}: not one of the read-only listings")
    if not shutil.which("vercel"):
        raise SystemExit("the `vercel` command is not on PATH in this shell")
    done = subprocess.run(["vercel", "api", path, "-X", "GET", "--raw"], capture_output=True, text=True, timeout=90,
                          stdin=subprocess.DEVNULL, cwd=cwd)
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise SystemExit(f"`vercel api {path}` gave no answer (exit {done.returncode}). Is the CLI logged in? This never logs in for you.")


def day(ms) -> str | None:
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).date().isoformat() if ms else None


def project(p: dict, domains: list[dict], deployment: dict, found_by: list[str]) -> dict:
    """The kept fields of one project. Nothing outside this function's return value is written anywhere."""
    link = p.get("link") or {}
    latest = (p.get("targets") or {}).get("production") or {}
    meta = latest.get("meta") or {}
    if link.get("org") and link.get("repo"):
        built, basis, branch = f"{link['org']}/{link['repo']}", "the project's git link", link.get("productionBranch")
    elif meta.get("githubCommitOrg") and meta.get("githubCommitRepo"):
        built, branch = f"{meta['githubCommitOrg']}/{meta['githubCommitRepo']}", meta.get("githubCommitRef")
        basis = "the git metadata of its latest production deployment (the project has no git link)"
    else:
        built, basis, branch = None, None, None
    name = p.get("name")
    # a *.vercel.app name other than the project's own can embed the team's name
    names = [d for d in domains if not d["name"].endswith(".vercel.app") or d["name"] == f"{name}.vercel.app"]
    production = None
    if latest:
        production = {"at": day(latest.get("createdAt")), "state": deployment.get("readyState") or latest.get("readyState"),
                      "commit": (meta.get("githubCommitSha") or "")[:12] or None,
                      "source": deployment.get("source"),
                      "dirty": {"1": True, "0": False}.get(str(meta.get("gitDirty"))) if "gitDirty" in meta else None,
                      "regions": sorted(deployment.get("regions") or [])}
    return {"name": name, "found_by": sorted(found_by), "built_from": built, "built_from_basis": basis, "branch": branch,
            "paused": p.get("paused") if "paused" in p else None,
            "default_region": p.get("serverlessFunctionRegion"),
            "domains": sorted(({"name": d["name"], "redirect": d.get("redirect")} for d in names), key=lambda d: d["name"]),
            "env_names": sorted({e["key"] for e in p.get("env") or [] if e.get("key") and "production" in (e.get("target") or [])}),
            "production": production}


def collect(domains: list[str] = (), projects: list[str] = (), repos: list[str] = ()) -> list[dict]:
    """One snapshot per Vercel team that holds something named. A run that names nothing is refused."""
    domains = sorted({d.lower().rstrip(".") for d in domains})
    projects, repos = sorted(set(projects)), sorted(set(repos))
    if not (domains or projects or repos):
        raise SystemExit("name at least one domain, project or repository to read")
    if bad := [r for r in repos if not REPO.match(r)]:
        raise SystemExit(f"a repository is named as owner/name: {', '.join(bad)}")
    version = subprocess.run(["vercel", "--version"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL).stdout.split()
    found: dict[str, list[str]] = {}   # project id or name -> what led to it
    missing = {"domains": [], "projects": [], "repos": []}
    with tempfile.TemporaryDirectory() as empty:
        for domain in domains:
            held = api(f"/v1/domains/{domain}/project-domains", empty).get("projectDomains") or []
            for row in held:
                found.setdefault(row["projectId"], []).append(f"the domain {row['name']}")
            if not held:
                missing["domains"].append(domain)
        for repo in repos:
            linked = [p for p in api(f"/v10/projects?repoUrl=https://github.com/{repo}", empty).get("projects") or []
                      if f"{(p.get('link') or {}).get('org')}/{(p.get('link') or {}).get('repo')}" == repo]
            for p in linked:
                found.setdefault(p["id"], []).append(f"the repository {repo}")
            if not linked:
                missing["repos"].append(repo)
        teams: dict[str, dict] = {}
        seen: dict[str, dict] = {}
        for ref, why in [(ref, why) for ref, why in found.items()] + [(name, [f"the project name {name}"]) for name in projects]:
            p = api(f"/v9/projects/{ref}", empty)
            if p.get("error") or not p.get("id"):
                if ref in projects:
                    missing["projects"].append(ref)
                continue
            if p["id"] in seen:   # named twice, by a domain and by its own name
                seen[p["id"]]["found_by"] = sorted(set(seen[p["id"]]["found_by"]) | set(why))
                continue
            held = api(f"/v9/projects/{p['id']}/domains", empty).get("domains") or []
            latest = ((p.get("targets") or {}).get("production") or {}).get("id")
            deployment = api(f"/v13/deployments/{latest}", empty) if latest else {}
            kept = project(p, held, deployment if not deployment.get("error") else {}, why)
            seen[p["id"]] = kept
            team = hashlib.sha256((p.get("accountId") or "unknown").encode()).hexdigest()[:8]
            teams.setdefault(team, {"service": "Vercel", "cloud": "vercel", "org": team, "read": datetime.date.today().isoformat(),
                                    "by": f"vercel CLI {version[-1] if version else ''}".strip() + " (vercel api, GET only)",
                                    "asked": {"domains": domains, "projects": projects, "repos": repos},
                                    "found_nothing_for": missing, "projects": []})["projects"].append(kept)
    for snap in teams.values():
        snap["projects"].sort(key=lambda p: p["name"])
    return list(teams.values())
