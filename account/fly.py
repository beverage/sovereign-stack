"""Read one Fly.io organisation through the `fly` command line, read-only.

Only the listing commands below are ever run. Values of settings never leave this function: for
environment variables and secrets it keeps the names and drops everything else. Machine ids, private
addresses, digests and the names of the people who deployed are dropped too.
"""
from __future__ import annotations

import datetime
import json
import subprocess

READS = {("apps", "list"), ("machine", "list"), ("volumes", "list"), ("secrets", "list"), ("releases",), ("certs", "list"), ("version",)}


def fly(*args: str):
    verb = tuple(a for a in args if not a.startswith("-"))[:2]
    if verb not in READS and verb[:1] not in READS:
        raise SystemExit(f"refusing to run `fly {' '.join(args)}`: not one of the read-only listings")
    done = subprocess.run(["fly", *args, "--json"], capture_output=True, text=True, timeout=90)
    if done.returncode:
        raise SystemExit(f"`fly {' '.join(args)}` failed: {done.stderr.strip()[:300]}")
    return json.loads(done.stdout or "null")


def collect(org: str) -> dict:
    version = subprocess.run(["fly", "version"], capture_output=True, text=True, timeout=30).stdout.split()
    apps = []
    for listed in sorted(fly("apps", "list", "--org", org) or [], key=lambda a: a["Name"]):
        name = listed["Name"]
        machines, env_names = [], set()
        for m in fly("machine", "list", "-a", name) or []:
            config, image = m.get("config") or {}, m.get("image_ref") or {}
            labels = image.get("labels") or {}
            env_names |= set((config.get("env") or {}).keys())
            machines.append({"region": m.get("region"), "state": m.get("state"), "updated": (m.get("updated_at") or "")[:10],
                             "image": "/".join(x for x in (image.get("registry"), image.get("repository")) if x),
                             "built_from": labels.get("GH_REPO"), "commit": (labels.get("GH_SHA") or "")[:12] or None})
        releases = fly("releases", "-a", name) or []
        latest = max(releases, key=lambda r: r.get("Version") or 0) if releases else None
        apps.append({
            "name": name, "status": listed.get("Status"), "machines": machines,
            "volumes": [{"region": v.get("region"), "size_gb": v.get("size_gb"), "state": v.get("state")}
                        for v in fly("volumes", "list", "-a", name) or []],
            "env_names": sorted(env_names),
            "secret_names": sorted(s["name"] for s in fly("secrets", "list", "-a", name) or [] if s.get("name")),
            "hostnames": sorted(c.get("Hostname") or c.get("hostname") for c in fly("certs", "list", "-a", name) or []
                                if c.get("Hostname") or c.get("hostname")),
            "last_release": {"version": latest.get("Version"), "status": latest.get("Status"), "at": (latest.get("CreatedAt") or "")[:10]} if latest else None,
        })
    return {"service": "Fly.io", "cloud": "fly", "org": org, "read": datetime.date.today().isoformat(),
            "by": f"fly CLI {version[1] if len(version) > 1 else ''}".strip(), "apps": apps}
