"""Read named zones of a Cloudflare account through its API, read-only.

Only GET requests to the listings below are ever made, and DNS records are read for the named zones
only. The token is read from the environment by name and sent to api.cloudflare.com only (or, given `api`, to a
simulated Cloudflare under sim/, with the scenario's own token). What is kept is what says where a hostname leads: the name, the
record type, whether Cloudflare proxies it, and the hostname it points at. Addresses are dropped (a
proxied record exists to hide them), and so is the text of TXT records, except the domains an SPF
record includes, which name who may send mail. Of a CAA record, only the issuer an `issue` or `issuewild`
tag names is kept: who may issue the zone's certificates. The account's own name is not kept: Cloudflare fills it
with an email address by default.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import urllib.error
import urllib.request

API = "https://api.cloudflare.com/client/v4"
TOKEN = "CLOUDFLARE_API_TOKEN"
READS = re.compile(r"^/(zones|zones/[0-9a-f]{32}/dns_records|accounts/[0-9a-f]{32}/pages/projects)$")
SPF_INCLUDE = re.compile(r"\binclude:([^\s\"]+)")
TARGETED = {"CNAME", "MX", "NS"}


def get(path: str, token: str, optional: bool = False, api: str = API) -> list[dict]:
    """Every page of one listing. An optional listing the token cannot read comes back empty."""
    if not READS.match(path):
        raise SystemExit(f"refusing to request {path}: not one of the read-only listings")
    out, page = [], 1
    while True:
        req = urllib.request.Request(f"{api}{path}?per_page=50&page={page}", headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.load(resp)
        except urllib.error.HTTPError as err:
            if optional:
                return out
            raise SystemExit(f"Cloudflare refused {path}: HTTP {err.code}. The token needs read access to zones and DNS.")
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            raise SystemExit(f"could not reach Cloudflare ({getattr(err, 'reason', None) or type(err).__name__})")
        result = body.get("result") or []
        out += result
        info = body.get("result_info") or {}
        if not result or page >= (info.get("total_pages") or 1):
            return out
        page += 1


def record(r: dict) -> dict:
    kind, content = r.get("type"), r.get("content") or ""
    kept = {"name": (r.get("name") or "").lower().rstrip("."), "type": kind, "proxied": bool(r.get("proxied"))}
    if kind in TARGETED:
        kept["target"] = content.lower().rstrip(".")
    elif kind == "TXT" and "v=spf1" in content:
        kept["spf_includes"] = SPF_INCLUDE.findall(content)
    elif kind == "CAA" and (issuer := caa_issuer(r)):
        kept["issuer"] = issuer
    return kept


def caa_issuer(r: dict) -> str | None:
    """The issuer a CAA `issue` or `issuewild` record names, from the API's `data` or from its content (`0 issue "x.org"`).

    Parameters after a semicolon are dropped; an empty issuer (`;`, nobody may issue) gives None, as do other tags.
    """
    data = r.get("data") or {}
    tag, value = data.get("tag"), data.get("value")
    if tag is None:
        parts = (r.get("content") or "").split(None, 2)
        tag, value = (parts[1], parts[2]) if len(parts) == 3 else (None, None)
    if tag not in ("issue", "issuewild") or value is None:
        return None
    issuer = value.strip().strip('"').split(";", 1)[0].strip().lower()
    return issuer or None


def within(host: str | None, zones: set[str]) -> bool:
    host = (host or "").lower().rstrip(".")
    return any(host == z or host.endswith("." + z) for z in zones)


def verify(token: str, api: str = API) -> dict:
    """Whether a token is active (GET /user/tokens/verify), as a connector shows it. Raises SystemExit when it is not."""
    req = urllib.request.Request(f"{api}/user/tokens/verify", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.load(resp)
    except urllib.error.HTTPError as err:
        raise SystemExit(f"Cloudflare did not accept the token (HTTP {err.code})")
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise SystemExit(f"could not reach Cloudflare ({getattr(err, 'reason', None) or type(err).__name__})")
    status = (body.get("result") or {}).get("status")
    if status != "active":
        raise SystemExit(f"Cloudflare says the token is {status or 'not valid'}")
    return {"status": status, "zones": sorted(z.get("name") for z in get("/zones", token, api=api))}


def collect(zones: list[str] | None, token: str | None = None, api: str = API, by: str = "Cloudflare API v4") -> list[dict]:
    """One snapshot per Cloudflare account that holds one of the named zones, or, with `zones` None, every zone the token sees.

    Only those zones are read. A Pages project is kept when one of its domains is in a named zone or
    a record in one points at it. Workers and buckets belong to the whole account and cannot be tied to
    a zone from these listings, so a read by zone leaves them out.
    """
    token = token or os.environ.get(TOKEN)
    if not token:
        raise SystemExit(f"{TOKEN} is not set in this shell. Export it here and run again; it is read by name and never printed.")
    every = get("/zones", token, api=api)
    wanted = {z.lower().rstrip(".") for z in zones} if zones is not None else {(z.get("name") or "").lower() for z in every}
    if not wanted:
        raise SystemExit("name at least one zone to read" if zones is not None else "the token sees no zone")
    listed = [z for z in every if (z.get("name") or "").lower() in wanted]
    if missing := sorted(wanted - {z["name"].lower() for z in listed}):
        raise SystemExit(f"not a zone this token can see: {', '.join(missing)}")
    accounts: dict[str, dict] = {}
    for zone in listed:
        account = (zone.get("account") or {}).get("id") or "unknown"
        snap = accounts.setdefault(account, {"service": "Cloudflare", "cloud": "cloudflare", "org": account[:8],
                                             "read": datetime.date.today().isoformat(), "by": by,
                                             "zones": [], "pages": []})
        records = [record(r) for r in get(f"/zones/{zone['id']}/dns_records", token, api=api)]
        snap["zones"].append({"name": zone.get("name"), "status": zone.get("status"), "plan": (zone.get("plan") or {}).get("name"),
                              "records": sorted(records, key=lambda r: (r["name"], r["type"]))})
    for account, snap in accounts.items():
        if account == "unknown":
            continue
        targets = {r.get("target") for z in snap["zones"] for r in z["records"]}
        for project in get(f"/accounts/{account}/pages/projects", token, optional=True, api=api):
            if not (any(within(d, wanted) for d in project.get("domains") or []) or project.get("subdomain") in targets):
                continue
            config = (project.get("source") or {}).get("config") or {}
            repo = f"{config['owner']}/{config['repo_name']}" if config.get("owner") and config.get("repo_name") else None
            snap["pages"].append({"name": project.get("name"), "subdomain": project.get("subdomain"),
                                  "domains": sorted(project.get("domains") or []), "built_from": repo,
                                  "branch": config.get("production_branch")})
    return list(accounts.values())
