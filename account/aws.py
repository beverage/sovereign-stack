"""Read an AWS account through its APIs, read-only, with requests signed by Signature Version 4 in the standard library.

Only three calls are ever made, all of them reads:

- STS GetCallerIdentity (the Query protocol): which account the credentials are in, and as whom;
- Resource Explorer Search (POST /Search) in the region of the account's aggregator index: what the account holds;
- Bedrock ListInferenceProfiles (GET /inference-profiles?type=APPLICATION) in each region asked: the account's own
  inference profiles, and for each the regions a request to it may be served in, from the model ARNs it lists.

What is kept says where something is: each resource's type, name and region, and each profile's name, model,
description and destination regions. Nothing a resource holds is read, and global resources (IAM) are counted, not kept.

Credentials are given by the caller: a simulated account's are written in its scenario (sim/), and a real account's
would come from the environment by name. The secret is used only to sign: it is never sent, written or printed.
`api` is where the endpoints are: None for AWS itself (https://<service>.<region>.amazonaws.com), or a simulated
AWS's address, under which each endpoint's host name is the first part of the path.

Standard library only.
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

AGENT = "sovereign-stack account read (read-only)"
ARN_REGION = re.compile(r"^arn:aws[a-z-]*:[a-z0-9-]+:([a-z0-9-]*):")


class Refused(Exception):
    """A read AWS did not answer, or answered with an error. The message says which call and why."""


# ---- Signature Version 4

def _hmac(key: bytes, text: str) -> bytes:
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).digest()


def sign(method: str, url: str, region: str, service: str, key_id: str, secret: str, body: bytes = b"",
         headers: dict | None = None, now: datetime.datetime | None = None, token: str | None = None) -> dict:
    """The headers that sign one request (Signature Version 4): X-Amz-Date, Authorization, and a session token if any.

    `headers` are signed as well as Host. The path is encoded once more, as AWS does for every service but S3.
    """
    parts = urlsplit(url)
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    signed = {k.lower(): " ".join(str(v).split()) for k, v in (headers or {}).items()}
    signed.update({"host": parts.netloc, "x-amz-date": stamp, **({"x-amz-security-token": token} if token else {})})
    names = sorted(signed)
    query = "&".join(sorted(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in parse_qsl(parts.query, keep_blank_values=True)))
    canonical = "\n".join([method, quote(parts.path or "/", safe="/-_.~"), query, "".join(f"{k}:{signed[k]}\n" for k in names),
                           ";".join(names), hashlib.sha256(body).hexdigest()])
    scope = f"{stamp[:8]}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode("utf-8")).hexdigest()])
    key = _hmac(_hmac(_hmac(_hmac(("AWS4" + secret).encode("utf-8"), stamp[:8]), region), service), "aws4_request")
    signature = hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return {"X-Amz-Date": stamp, **({"X-Amz-Security-Token": token} if token else {}),
            "Authorization": f"AWS4-HMAC-SHA256 Credential={key_id}/{scope}, SignedHeaders={';'.join(names)}, Signature={signature}"}


# ---- asking

def endpoint(host: str, api: str | None) -> str:
    return f"https://{host}" if api is None else f"{api}/{host}"


def _call(method: str, host: str, path: str, region: str, service: str, creds: dict, api: str | None,
          body: bytes = b"", kind: str | None = None, what: str = "") -> bytes:
    url = endpoint(host, api) + path
    more = {"Content-Type": kind} if kind else {}
    signed = sign(method, url, region, service, creds["key_id"], creds["secret"], body, more, token=creds.get("token"))
    req = urllib.request.Request(url, data=body if method == "POST" else None, method=method,
                                 headers={"User-Agent": AGENT, **more, **signed})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read(8 * 1024 * 1024)
    except urllib.error.HTTPError as err:
        said = err.read(4096).decode("utf-8", "replace")
        code = re.search(r"<Code>([^<]+)</Code>", said) or re.search(r'"(?:__type|code)"\s*:\s*"([^"]+)"', said)
        raise Refused(f"AWS refused {what} (HTTP {err.code}{', ' + code[1] if code else ''})") from None
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise Refused(f"could not reach AWS for {what} ({getattr(err, 'reason', None) or type(err).__name__})") from None


def who(creds: dict, api: str | None = None) -> dict:
    """STS GetCallerIdentity: the account, and the identity's kind and name (an IAM user, or a role a session assumed)."""
    body = urlencode({"Action": "GetCallerIdentity", "Version": "2011-06-15"}).encode()
    got = ET.fromstring(_call("POST", "sts.amazonaws.com", "/", "us-east-1", "sts", creds, api, body,
                              "application/x-www-form-urlencoded; charset=utf-8", "GetCallerIdentity"))
    found = {e.tag.rsplit("}", 1)[-1]: (e.text or "").strip() for e in got.iter()}  # by local name: the answer has a namespace
    account, arn = found.get("Account"), found.get("Arn") or ""
    if not account:
        raise Refused("STS answered GetCallerIdentity without an account")
    kind, _, rest = arn.split(":", 5)[-1].partition("/")
    return {"account": account, "kind": kind, "name": rest.split("/")[0] if rest else kind}


def resources(creds: dict, region: str, api: str | None = None) -> list[dict]:
    """Every resource Resource Explorer lists, from the index in `region` (the account's aggregator index)."""
    out, token = [], None
    for _ in range(50):  # at most 50 pages of 100
        body = json.dumps({"QueryString": "", "MaxResults": 100, **({"NextToken": token} if token else {})}).encode()
        got = json.loads(_call("POST", f"resource-explorer-2.{region}.amazonaws.com", "/Search", region, "resource-explorer-2",
                               creds, api, body, "application/json", "Resource Explorer Search"))
        out += got.get("Resources") or []
        token = got.get("NextToken")
        if not token:
            break
    return out


def profiles(creds: dict, region: str, api: str | None = None) -> list[dict]:
    """The account's own Bedrock inference profiles in `region` (ListInferenceProfiles, type APPLICATION)."""
    out, token = [], None
    for _ in range(50):
        query = urlencode({"maxResults": 100, "type": "APPLICATION", **({"nextToken": token} if token else {})})
        got = json.loads(_call("GET", f"bedrock.{region}.amazonaws.com", f"/inference-profiles?{query}", region, "bedrock",
                               creds, api, what=f"ListInferenceProfiles in {region}"))
        out += got.get("inferenceProfileSummaries") or []
        token = got.get("nextToken")
        if not token:
            break
    return out


def _region(arn: str) -> str | None:
    m = ARN_REGION.match(arn or "")
    return m[1] if m and m[1] else None


def collect(creds: dict, explorer: str, bedrock: list[str], api: str | None = None, by: str = "AWS APIs (STS, Resource Explorer, Bedrock)",
            today: str | None = None) -> dict:
    """One read of the account: who, what Resource Explorer lists in `explorer`, and the inference profiles in each of `bedrock`."""
    me = who(creds, api)
    listed = resources(creds, explorer, api)
    kept = [{"type": r.get("ResourceType"), "service": r.get("Service"), "region": r.get("Region"),
             "name": re.split(r"[:/]", r.get("Arn") or "")[-1], "arn": r.get("Arn")}
            for r in listed if r.get("Region") not in (None, "", "global")]
    profiled = []
    for region in bedrock:
        for p in profiles(creds, region, api):
            models = [m.get("modelArn") or "" for m in p.get("models") or []]
            profiled.append({"name": p.get("inferenceProfileName"), "id": p.get("inferenceProfileId"), "region": region,
                             "status": p.get("status"), "type": p.get("type"), "description": (p.get("description") or "")[:300],
                             "model": sorted({m.rsplit("/", 1)[-1] for m in models if "/" in m}),
                             "destinations": sorted({r for r in map(_region, models) if r})})
    return {"service": "AWS", "cloud": "aws", "org": me["account"], "read": today or datetime.date.today().isoformat(), "by": by,
            "identity": {"kind": me["kind"], "name": me["name"]}, "asked": {"explorer": explorer, "bedrock": list(bedrock)},
            "resources": sorted(kept, key=lambda r: (r["type"] or "", r["name"])), "global_resources": len(listed) - len(kept),
            "profiles": sorted(profiled, key=lambda p: (p["region"], p["name"] or ""))}
