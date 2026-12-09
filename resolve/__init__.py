"""Where a hostname answers, from public evidence alone: public DNS and the address ranges providers publish.

A read asks public DNS (DNS over HTTPS) for a name's A and AAAA records, follows its CNAME chain, and
matches each address against the lists providers publish: AWS (`ip-ranges.json`, which carries the
region), Google Cloud (`cloud.json`, by region) and Google's own network (`goog.json`), Cloudflare,
Fastly, and Azure's service tags. An address in none of them is looked up in the regional internet
registry (RDAP), which says who holds the block. No key is needed for any of it.

A read is saved as one file under resolve/reads/ and folded into the store by `sync`, which every scan
calls, so the store rebuilds from a clone with no network. What a read keeps is what says where the name
leads: the names in the chain, and for each address the range it falls in, the list or registry that
says so (with its address and publication mark), the provider and the region the list gives. The
addresses themselves and every other piece of record text are dropped, and a registry's contacts are
never kept: only the organisation it records as the block's holder.

What an address shows, read strictly:

- in a regional range (an AWS region, a Google Cloud region, an Azure region): the name answered from
  that region on that date, for that asker. It is DNS evidence with a date, never what the code states,
  and the same name can answer from elsewhere for another asker or on another day.
- in an anycast or CDN range (Cloudflare, CloudFront, Global Accelerator, Fastly, Google's own network,
  Azure Front Door): who fronts the name, not where the service behind it runs. No region.
- in a block a registry records for an organisation: who holds the address. No region: the registry's
  country is the holder's, not the machine's.
- a name in the CNAME chain under a provider's domain: names that provider. A CDN's domain makes it the
  front; a name that carries a region code (as the seed table's cloud patterns read one) gives that
  region, as DNS evidence.

Nodes and edges this module writes, all with basis "public DNS" and the date of the read:

    (:Resolution {name, read, by, status, chain, ...})        one per saved read; name is the hostname
    (Resolution)-[:FOR]->(Service)                           the service the hostname itself is, by the seed table
    (Resolution)-[:ALIAS_OF {name}]->(Service)               a name in its chain falls under that service's hosts
    (Resolution)-[:FRONTED_BY {ranges, names, lists}]->(Org) an anycast or CDN range, or a CDN's domain in the chain (names)
    (Resolution)-[:ANSWERS_FROM {shows, ranges}]->(Org)      a regional cloud range ('region') or a registry's holder ('holder')
    (Resolution)-[:ANSWERS_IN {ranges, names}]->(Region)     a regional cloud range, or a region code in a chain name (names)
    (Asset)-[:RESOLVED_AS {host, files}]->(Resolution)       the asset's repository writes this hostname for that service

None of them is the code's (Asset)-[:IN]->(Region): a page that reads only IN never sees a DNS region,
and the open region questions stay open. A page that shows these says they come from DNS, and the date.
"""
from __future__ import annotations

import datetime
import ipaddress
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from fnmatch import fnmatchcase
from pathlib import Path

READS = Path(__file__).resolve().parent / "reads"
HOME = READS.parent.parent  # the repository's own folder: a read's file is named relative to it when it is inside
AGENT = "sovereign-stack resolve (public DNS and published ranges)"
BASIS = "public DNS"

# DNS over HTTPS, JSON form. The Google endpoint is asked with no client subnet, so the answer does not
# depend on the asker's own network (it still depends on where the resolver itself sits).
RESOLVERS = {
    "google": ("https://dns.google/resolve", {"edns_client_subnet": "0.0.0.0/0"}, {},
               "public DNS over HTTPS (dns.google JSON API), asked with no client subnet"),
    "cloudflare": ("https://cloudflare-dns.com/dns-query", {}, {"Accept": "application/dns-json"},
                   "public DNS over HTTPS (cloudflare-dns.com JSON API)"),
}
TYPES = {"A": 1, "AAAA": 28}
CNAME = 5

# The lists providers publish, in the order an address is checked. `org` is the seed table's
# organisation that publishes the list.
LISTS = {
    "cloudflare": {"url": "https://api.cloudflare.com/client/v4/ips", "org": "Cloudflare", "what": "Cloudflare's published address list"},
    "fastly": {"url": "https://api.fastly.com/public-ip-list", "org": None, "holder": "Fastly", "what": "Fastly's published address list"},
    "aws": {"url": "https://ip-ranges.amazonaws.com/ip-ranges.json", "org": "Amazon", "what": "AWS ip-ranges.json"},
    "gcp": {"url": "https://www.gstatic.com/ipranges/cloud.json", "org": "Google", "what": "Google Cloud's cloud.json"},
    "google": {"url": "https://www.gstatic.com/ipranges/goog.json", "org": "Google", "what": "Google's goog.json"},
    "azure": {"url": "https://www.microsoft.com/en-us/download/details.aspx?id=56519", "org": "Microsoft",
              "what": "Azure's published service tags (ServiceTags_Public)"},
}
AWS_FRONTS = {"CLOUDFRONT", "CLOUDFRONT_ORIGIN_FACING", "GLOBALACCELERATOR"}
AZURE_FRONTS = ("AzureFrontDoor", "AzureCDN")
# Names a CDN or anycast front answers under. A CNAME into one of these says who fronts the name.
FRONT_NAMES = {
    "*.cloudfront.net": ("Amazon", "Amazon CloudFront"),
    "*.awsglobalaccelerator.com": ("Amazon", "AWS Global Accelerator"),
    "*.cdn.cloudflare.net": ("Cloudflare", "Cloudflare"),
    "*.fastly.net": (None, "Fastly"), "*.fastlylb.net": (None, "Fastly"),
    "*.akamaiedge.net": (None, "Akamai"), "*.edgekey.net": (None, "Akamai"), "*.edgesuite.net": (None, "Akamai"),
    "*.azurefd.net": ("Microsoft", "Azure Front Door"), "*.azureedge.net": ("Microsoft", "Azure CDN"),
    "ghs.googlehosted.com": ("Google", "Google's front end"),
}
# Which registry holds which part of the address space: IANA's RDAP bootstrap files (RFC 9224).
BOOTSTRAP = ("https://data.iana.org/rdap/ipv4.json", "https://data.iana.org/rdap/ipv6.json")
REGISTRIES = {"ripe": "RIPE NCC", "arin": "ARIN", "apnic": "APNIC", "lacnic": "LACNIC", "afrinic": "AFRINIC"}
CONSTRAINTS = {"Resolution": "name"}


# ---- reading (the only part that touches the network)

def _get(url: str, headers: dict | None = None, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def ask(host: str, resolver: str = "google") -> dict:
    """The public DNS answer for a name: its CNAME chain and its addresses, from A and AAAA queries."""
    base, extra, headers, _ = RESOLVERS[resolver]
    asked, cnames, addresses, status = [], {}, [], None
    for rtype, code in TYPES.items():
        url = f"{base}?{urllib.parse.urlencode({'name': host, 'type': rtype, **extra})}"
        asked.append(url)
        body = json.loads(_get(url, headers, timeout=20))
        status = body.get("Status") if status in (None, 0) else status
        for r in body.get("Answer") or []:
            name, data = r["name"].lower().rstrip("."), r["data"].lower().rstrip(".")
            if r["type"] == CNAME:
                cnames[name] = data
            elif r["type"] == code:
                addresses.append((rtype, data))
    chain = [host]
    while chain[-1] in cnames and cnames[chain[-1]] not in chain:
        chain.append(cnames[chain[-1]])
    return {"asked": asked, "status": status, "chain": chain, "addresses": sorted(set(addresses))}


class Ranges:
    """The published lists, fetched once per run and indexed by prefix length."""

    def __init__(self):
        self.tables: dict[str, dict[int, dict[int, dict[int, list[dict]]]]] = {}
        self.marks: dict[str, dict] = {}
        self.registry = Registry()

    def load(self) -> "Ranges":
        for key in LISTS:
            try:
                rows, mark = getattr(self, f"_{key}")()
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as err:
                self.marks[key] = {"url": LISTS[key]["url"], "error": f"not read: {err}"}
                continue
            table: dict[int, dict[int, dict[int, list[dict]]]] = {4: {}, 6: {}}
            for prefix, entry in rows:
                net = ipaddress.ip_network(prefix, strict=False)
                table[net.version].setdefault(net.prefixlen, {}).setdefault(int(net.network_address), []).append(entry)
            self.tables[key] = table
            self.marks[key] = {"url": LISTS[key]["url"], **mark}
        return self

    def _cloudflare(self):
        body = json.loads(_get(LISTS["cloudflare"]["url"]))["result"]
        return [(p, {}) for p in body["ipv4_cidrs"] + body["ipv6_cidrs"]], {"etag": body.get("etag")}

    def _fastly(self):
        body = json.loads(_get(LISTS["fastly"]["url"]))
        return [(p, {}) for p in body["addresses"] + body["ipv6_addresses"]], {}

    def _aws(self):
        body = json.loads(_get(LISTS["aws"]["url"]))
        rows = [(p["ip_prefix"], {"region": p["region"], "tag": p["service"]}) for p in body["prefixes"]]
        rows += [(p["ipv6_prefix"], {"region": p["region"], "tag": p["service"]}) for p in body["ipv6_prefixes"]]
        return rows, {"published": body.get("createDate"), "sync_token": body.get("syncToken")}

    def _google_list(self, key):
        body = json.loads(_get(LISTS[key]["url"]))
        rows = [(p.get("ipv4Prefix") or p.get("ipv6Prefix"), {"region": p.get("scope"), "tag": p.get("service")}) for p in body["prefixes"]]
        return rows, {"published": body.get("creationTime"), "sync_token": body.get("syncToken")}

    def _gcp(self):
        return self._google_list("gcp")

    def _google(self):
        return self._google_list("google")

    def _azure(self):
        # The file's address changes every week; the download page names the current one.
        page = _get(LISTS["azure"]["url"]).decode("utf-8", "replace")
        found = sorted(set(re.findall(r"https://download\.microsoft\.com/download/[^\"'\s]+/ServiceTags_Public_\d{8}\.json", page)))
        if not found:
            raise ValueError("the download page names no ServiceTags_Public file")
        body = json.loads(_get(found[-1], timeout=120))
        rows = [(p, {"region": v["properties"].get("region") or None, "tag": v["name"]})
                for v in body["values"] for p in v["properties"].get("addressPrefixes") or []]
        return rows, {"file": found[-1], "published": re.search(r"_(\d{8})\.json$", found[-1]).group(1), "change": body.get("changeNumber")}

    def match(self, address: str) -> dict | None:
        """The most specific published range an address falls in, across every list read."""
        ip = ipaddress.ip_address(address)
        width, best = ip.max_prefixlen, {}
        for key, table in self.tables.items():
            for plen in sorted(table[ip.version], reverse=True):
                net = int(ip) >> (width - plen) << (width - plen)
                if entries := table[ip.version][plen].get(net):
                    best[key] = (plen, net, entries)
                    break
        if "gcp" in best:
            best.pop("google", None)  # cloud.json is the part of goog.json that customers run in
        if not best:
            return None
        key, (plen, net, entries) = max(best.items(), key=lambda kv: kv[1][0])
        tags = sorted({e["tag"] for e in entries if e.get("tag")})
        regions = sorted({e["region"] for e in entries if e.get("region")})
        out = {"list": key, "range": str(ipaddress.ip_network((net, plen)))}
        if key == "aws" and tags:
            # an AWS prefix is listed under AMAZON and again under the service that uses it; the service says more
            out["tags"] = [t for t in tags if t != "AMAZON"] or tags
        elif tags:
            # an Azure prefix can carry a dozen service tags; the front tags first, since they decide what the address shows
            out["tags"] = sorted(tags, key=lambda t: (not t.startswith(AZURE_FRONTS), "." not in t, t))[:8]
        if len(regions) == 1:
            out["region"] = regions[0]
        elif regions:
            out["regions"] = regions
        return out


class Registry:
    """Who a regional internet registry records as holding an address's block, over RDAP. Organisations only.

    The registry is found from IANA's bootstrap files and asked directly. Blocks already looked up in this run
    are answered from memory, and a registry that asks the caller to slow down is asked again after a pause.
    """

    def __init__(self):
        self.bases: list[tuple] | None = None
        self.blocks: list[dict] = []

    def _base(self, ip) -> str | None:
        if self.bases is None:
            self.bases = []
            for url in BOOTSTRAP:
                for nets, urls in json.loads(_get(url))["services"]:
                    base = next((u for u in urls if u.startswith("https://")), urls[0])
                    self.bases += [(ipaddress.ip_network(n), base) for n in nets]
        held = [(net, base) for net, base in self.bases if net.version == ip.version and ip in net]
        return max(held, key=lambda nb: nb[0].prefixlen)[1] if held else None

    def lookup(self, address: str) -> dict | None:
        ip = ipaddress.ip_address(address)
        if known := next((b for b in self.blocks if ip in ipaddress.ip_network(b["range"])), None):
            return known
        try:
            base = self._base(ip)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
            return None
        if base is None:
            return None
        url = f"{base}ip/{address}"
        # The most specific block can be a customer's assignment with no organisation named; its parent names the holder.
        for _ in range(4):
            got = self._fetch(url)
            if got is None:
                return None
            body, final = got
            nets = [ipaddress.ip_network(f"{c.get('v4prefix') or c.get('v6prefix')}/{c['length']}") for c in body.get("cidr0_cidrs") or []]
            if not nets and body.get("startAddress") and body.get("endAddress"):
                nets = list(ipaddress.summarize_address_range(ipaddress.ip_address(body["startAddress"]), ipaddress.ip_address(body["endAddress"])))
            block = next((n for n in nets if ip in n), None)
            holders = []
            for e in body.get("entities") or []:
                card = (e.get("vcardArray") or [None, []])[1]
                kind = next((x[3] for x in card if x[0] == "kind"), None)
                name = next((x[3] for x in card if x[0] == "fn"), None)
                # registrant organisations only: a maintainer object or a person named as a contact is never kept
                if "registrant" in (e.get("roles") or []) and kind == "org" and name and not (e.get("handle") or "").endswith("-MNT"):
                    holders.append(name)
            if block and holders:
                break
            url = next((x.get("href") for x in body.get("links") or [] if x.get("rel") in ("up", "rdap-up") and x.get("href")), None)
            if not url:
                return None
        else:
            return None
        host = urllib.parse.urlparse(final).hostname or ""
        # the address of the block itself, never of the address asked about
        where = f"{final.split('/ip/')[0]}/ip/" if "/ip/" in final else f"{base}ip/"
        found = {"list": "registry", "range": str(block), "holder": "; ".join(sorted(set(holders))),
                 "registry": next((v for k, v in REGISTRIES.items() if k in host), host), "source": f"{where}{block}"}
        self.blocks.append(found)
        return found

    @staticmethod
    def _fetch(url: str) -> tuple[dict, str] | None:
        for pause in (0, 2, 5, 10):
            time.sleep(pause)
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/rdap+json"}),
                                            timeout=30) as resp:
                    return json.load(resp), resp.geturl()
            except urllib.error.HTTPError as err:
                if err.code not in (429, 500, 502, 503, 504):
                    return None
            except (urllib.error.URLError, TimeoutError, ValueError):
                pass
        return None


def read(host: str, ranges: Ranges, resolver: str = "google", today: str | None = None) -> dict:
    """One saved read of a hostname. Addresses are matched and then dropped."""
    host = host.lower().rstrip(".")
    answer = ask(host, resolver)
    groups: dict[tuple, dict] = {}
    unmatched = {"IPv4": 0, "IPv6": 0}
    for rtype, address in answer["addresses"]:
        family = "IPv4" if rtype == "A" else "IPv6"
        found = ranges.match(address) or ranges.registry.lookup(address)
        if found is None:
            unmatched[family] += 1
            continue
        g = groups.setdefault((family, found["list"], found["range"]), {"family": family, "count": 0, **found})
        g["count"] += 1
    status = {0: "answered", 3: "no such name"}.get(answer["status"], f"DNS status {answer['status']}")
    if status == "answered" and not answer["addresses"]:
        status = "no address"
    return {"host": host, "read": today or datetime.date.today().isoformat(), "by": RESOLVERS[resolver][3], "asked": answer["asked"],
            "status": status, "chain": answer["chain"], "addresses": sorted(groups.values(), key=lambda g: (g["family"], g["range"])),
            "unmatched": unmatched, "lists": ranges.marks}


def save(snap: dict, folder: Path = READS) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{snap['host']}.json"
    path.write_text(json.dumps(snap, indent=1, sort_keys=False) + "\n")
    return path


def saved(folder: Path = READS) -> list[dict]:
    return [{**json.loads(p.read_text()), "file": p.name} for p in sorted(Path(folder).glob("*.json"))]


# ---- what a saved read shows (no network from here on)

def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def _org_for_holder(seed, holder: str) -> str | None:
    """The seed table's organisation a registry's holder is, by its name or its legal entity. No guess beyond that."""
    wanted = {_norm(h) for h in holder.split(";")}
    return next((o["name"] for o in seed.orgs if {_norm(o["name"]), _norm(o.get("entity") or "")} & wanted), None)


def _list_words(snap: dict, key: str) -> str:
    mark = snap["lists"].get(key) or {}
    when = mark.get("published") or (f"etag {mark['etag']}" if mark.get("etag") else None)
    return f"{LISTS[key]['what']} ({mark.get('file') or mark.get('url') or LISTS[key]['url']}{', published ' + when if when else ''}, read {snap['read']})"


def shows(snap: dict, seed) -> list[dict]:
    """What each part of a saved read shows: a front, a region, a holder, or a provider's name in the chain."""
    out = []
    asked = f"{snap['host']} through {snap['by']} on {snap['read']}"
    for g in snap["addresses"]:
        n = f"{g['count']} {g['family']} address{'es' if g['count'] != 1 else ''} in {g['range']}"
        tags = f" ({', '.join(g['tags'])})" if g.get("tags") else ""
        if g["list"] == "registry":
            org = _org_for_holder(seed, g["holder"])
            out.append({"kind": "holder", "org": org, "holder": g["holder"], "range": g["range"], "family": g["family"], "list": "registry",
                        "text": f"{asked}: {n}, a block {g['registry']} records as held by {g['holder']} ({g['source']}, read {snap['read']}). "
                                "Who holds the address, not where the machine is."})
            continue
        spec = LISTS[g["list"]]
        org = spec["org"]
        front = (g["list"] in ("cloudflare", "fastly", "google") or (g["list"] == "aws" and (set(g.get("tags") or []) & AWS_FRONTS or g.get("region") == "GLOBAL"))
                 or (g["list"] == "azure" and any(t.startswith(AZURE_FRONTS) for t in g.get("tags") or []))
                 or (g["list"] == "gcp" and g.get("region") == "global"))
        where = _list_words(snap, g["list"])
        base = {"org": org, "holder": spec.get("holder") or org, "range": g["range"], "family": g["family"], "list": g["list"]}
        if front:
            out.append({**base, "kind": "front", "text": f"{asked}: {n}, which {where} lists{tags} as a network that answers from many "
                                                      "places at once (anycast or CDN). It says who fronts the name, not where the service behind it runs."})
        elif g.get("region"):
            cloud = {"aws": "aws", "gcp": "gcp", "azure": "azure"}[g["list"]]
            out.append({**base, "kind": "region", "region": f"{cloud}:{g['region']}", "cloud": cloud, "code": g["region"],
                        "text": f"{asked}: {n}, which {where} lists for {g['region']}{tags}. Where the name answered on that date, "
                                "for that asker; the code does not state it."})
        else:
            listed = f"for several regions ({', '.join(g['regions'])})" if g.get("regions") else "with no region"
            out.append({**base, "kind": "holder", "text": f"{asked}: {n}, which {where} lists {listed}{tags}. Whose network, not where."})
    for name in snap["chain"][1:]:
        alias = f"{asked}: {snap['host']} is an alias (CNAME chain {' -> '.join(snap['chain'])}) of {name}"
        for glob, (org, front) in FRONT_NAMES.items():
            if fnmatchcase(name, glob):
                out.append({"kind": "front", "org": org, "holder": front, "name": name, "list": "alias",
                            "text": f"{alias}, a name under {front}'s domain ({glob}). It says who fronts the name, not where the service runs."})
        if svc := seed.by_host(name):
            out.append({"kind": "alias", "service": svc.name, "name": name, "text": f"{alias}, a name the seed table reads as {svc.name}."})
        for cloud in seed.clouds.values():
            if code := cloud.region_in_host(name):
                out.append({"kind": "region", "region": f"{cloud.name}:{code}", "cloud": cloud.name, "code": code, "name": name, "list": "alias",
                            "text": f"{alias}, a name that carries the {cloud.name} region {code}. Where the name answered on that date; "
                                    "the code does not state it."})
    return out


def summary(snap: dict, seed) -> str:
    """One line: what the read shows, for the command line and the node."""
    if snap["status"] != "answered":
        return f"{snap['host']}: {snap['status']} ({snap['by']}, {snap['read']})"
    parts = []
    for s in shows(snap, seed):
        who = s.get("org") or s.get("holder") or s.get("service")
        if s["kind"] == "front":
            parts.append(f"fronted by {who}")
        elif s["kind"] == "region":
            parts.append(f"answers in {s['region']}")
        elif s["kind"] == "holder":
            parts.append(f"address held by {who}" + (" (per the registry)" if s.get("list") == "registry" else ""))
        else:
            parts.append(f"alias of {who}")
    gone = sum(snap["unmatched"].values())
    if gone:
        parts.append(f"{gone} address{'es' if gone != 1 else ''} in no published list or registry answer")
    chain = f" via {' -> '.join(snap['chain'][1:])}" if len(snap["chain"]) > 1 else ""
    return f"{snap['host']}{chain}: {'; '.join(dict.fromkeys(parts)) or 'no address shows anything'} ({snap['read']})"


# ---- the hostnames a store holds

HELD = {
    "code": """
        MATCH (f:File)-[u:USES]->(s:Service {kind: 'hosted'})
        WHERE u.via STARTS WITH 'host ' AND NOT f.test AND NOT f.probe
        OPTIONAL MATCH (w:Workspace {constructed: true})-[:INCLUDES]->(:Repo {name: f.repo})
        RETURN substring(u.via, 5) AS host, s.name AS service, f.repo AS repo, u.evidence AS evidence, count(w) > 0 AS constructed
        ORDER BY host, repo, evidence""",
    "zone": """
        MATCH (z:Zone)-[:HAS_HOST]->(h:Host) WHERE NOT h.name STARTS WITH '_'
        RETURN h.name AS host, null AS service, null AS repo, 'a hostname in the zone ' + z.name + ' (' + h.evidence + ')' AS evidence,
               false AS constructed ORDER BY host""",
}


def held(conn) -> list[dict]:
    """Hostnames the store holds: written in a scanned repository's code (tests and probes left out), or in a DNS zone read."""
    out: dict[str, dict] = {}
    for kind, cypher in HELD.items():
        for r in conn.execute(cypher):
            h = out.setdefault(r["host"], {"host": r["host"], "service": r["service"], "repos": [], "evidence": [], "kinds": [],
                                           "constructed": True})
            h["repos"] += [r["repo"]] if r["repo"] and r["repo"] not in h["repos"] else []
            h["evidence"].append(f"{r['repo']} {r['evidence']}" if r["repo"] else r["evidence"])
            h["kinds"] += [kind] if kind not in h["kinds"] else []
            h["constructed"] = h["constructed"] and bool(r["constructed"])
    return sorted(out.values(), key=lambda h: h["host"])


# ---- into the store

def _rows(conn, cypher: str, data: list[dict]) -> None:
    if data:
        conn.execute(cypher, {"rows": data})


def sync(conn, seed, folder: Path = READS, only: set[str] | None = None) -> dict:
    """Fold the saved reads (all, or only the named hosts) into the store. Safe to run again: it clears what it wrote first."""
    for label, prop in CONSTRAINTS.items():
        conn.execute(f"CREATE CONSTRAINT {label.lower()}_{prop} IF NOT EXISTS FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE")
    conn.execute("MATCH (n:Resolution) DETACH DELETE n")
    snaps = [s for s in saved(folder) if only is None or s["host"] in only]
    nodes, fors, aliases, fronts, froms, places = [], [], [], {}, {}, {}
    for snap in snaps:
        seen = shows(snap, seed) if snap["status"] == "answered" else []
        lists = sorted(k for k, m in snap["lists"].items() if "error" not in m)
        nodes.append({"name": snap["host"], "read": snap["read"], "by": snap["by"], "basis": BASIS, "status": snap["status"],
                      "chain": snap["chain"], "asked": snap["asked"], "file": _where(Path(folder) / snap["file"]),
                      "ipv4": sum(g["count"] for g in snap["addresses"] if g["family"] == "IPv4") + snap["unmatched"]["IPv4"],
                      "ipv6": sum(g["count"] for g in snap["addresses"] if g["family"] == "IPv6") + snap["unmatched"]["IPv6"],
                      "unmatched": sum(snap["unmatched"].values()), "lists": lists,
                      "lists_not_read": sorted(k for k, m in snap["lists"].items() if "error" in m),
                      "holders": sorted({s["holder"] for s in seen if s["kind"] in ("holder", "front") and not s.get("org") and s.get("holder")}),
                      "summary": summary(snap, seed)})
        if svc := seed.by_host(snap["host"]):
            fors.append({"host": snap["host"], "service": svc.name})
        for s in seen:
            key = (snap["host"], s.get("org") or s.get("region") or s.get("service"))
            if s["kind"] == "alias":
                aliases.append({"host": snap["host"], "service": s["service"], "name": s["name"], "read": snap["read"], "evidence": s["text"]})
            elif s["kind"] == "front" and s.get("org"):
                _gather(fronts, key, snap, s, org=s["org"])
            elif s["kind"] == "region":
                _gather(places, key, snap, s, region=s["region"], cloud=s["cloud"], code=s["code"])
                if s.get("org"):
                    _gather(froms, (snap["host"], s["org"]), snap, s, org=s["org"], shows="region")
            elif s["kind"] == "holder" and s.get("org"):
                _gather(froms, key, snap, s, org=s["org"], shows="holder")
    _rows(conn, "UNWIND $rows AS r CREATE (n:Resolution) SET n = r", nodes)
    _rows(conn, "UNWIND $rows AS r MATCH (n:Resolution {name: r.host}), (s:Service {name: r.service}) MERGE (n)-[:FOR]->(s)", fors)
    _rows(conn, "UNWIND $rows AS r MATCH (n:Resolution {name: r.host}), (s:Service {name: r.service}) MERGE (n)-[e:ALIAS_OF {name: r.name}]->(s) "
                f"SET e.basis = '{BASIS}', e.read = r.read, e.evidence = r.evidence, e.host = r.host", aliases)
    edge = f"SET e.basis = '{BASIS}', e.host = r.host, e.read = r.read, e.ranges = r.ranges, e.names = r.names, e.lists = r.lists, e.evidence = r.evidence"
    _rows(conn, "UNWIND $rows AS r MATCH (n:Resolution {name: r.host}), (o:Org {name: r.org}) MERGE (n)-[e:FRONTED_BY]->(o) " + edge, list(fronts.values()))
    _rows(conn, "UNWIND $rows AS r MATCH (n:Resolution {name: r.host}), (o:Org {name: r.org}) MERGE (n)-[e:ANSWERS_FROM]->(o) "
                + edge + ", e.shows = r.shows", list(froms.values()))
    # a region a list names and the seed table does not is kept, as the account reads keep one, and shown as "place not recorded"
    _rows(conn, "UNWIND $rows AS r MATCH (n:Resolution {name: r.host}) MERGE (g:Region {key: r.region}) ON CREATE SET g.cloud = r.cloud, g.code = r.code "
                "MERGE (n)-[e:ANSWERS_IN]->(g) " + edge, list(places.values()))
    # an asset is tied to a read only when its own repository writes that hostname for that service, outside tests and probes
    conn.execute("MATCH (n:Resolution)-[:FOR]->(s:Service) MATCH (f:File)-[u:USES]->(s) WHERE u.via = 'host ' + n.name AND NOT f.test AND NOT f.probe "
                 "MATCH (:Repo {name: f.repo})-[:HAS_ASSET]->(a:Asset {kind: 'use'})-[:OF]->(s) "
                 "WITH a, n, collect(DISTINCT u.evidence) AS files MERGE (a)-[e:RESOLVED_AS]->(n) "
                 f"SET e.host = n.name, e.files = files, e.read = n.read, e.basis = '{BASIS}'")
    tied = conn.execute("MATCH (:Asset)-[e:RESOLVED_AS]->(:Resolution) RETURN count(e) AS n").fetchone()["n"]
    return {"reads": len(nodes), "fronts": len(fronts), "regions": len(places), "holders": len(froms), "aliases": len(aliases), "assets": tied}


def _where(path: Path) -> str:
    path = Path(path).resolve()
    return path.relative_to(HOME).as_posix() if path.is_relative_to(HOME) else str(path)


def _gather(into: dict, key: tuple, snap: dict, s: dict, **more) -> None:
    """Several ranges can show the same thing (two Cloudflare ranges, an IPv4 and an IPv6 range): one edge, every range on it."""
    row = into.setdefault(key, {"host": snap["host"], "read": snap["read"], "ranges": [], "names": [], "lists": [], "evidence": "", **more})
    for value, field in ((s.get("range"), "ranges"), (s.get("name"), "names"), (s["list"], "lists")):
        if value and value not in row[field]:
            row[field].append(value)
    if more.get("shows") == "region":
        row["shows"] = "region"  # one of that organisation's addresses answered from a region: the edge says so
    if s["text"] not in row["evidence"]:
        row["evidence"] = f"{row['evidence']} {s['text']}".strip()
