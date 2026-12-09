"""Turn raw evidence into USES edges. Attribute from evidence, never from a variable's name.

Order of evidence for an environment variable:
  1. a provider hostname in its default value                                   -> high
  2. the comments directly above it, or a README / compose line that names it   -> medium
  3. a vendor word in its name, only if code evidence (hostname or SDK import)
     for that vendor exists somewhere in the repo                               -> medium
  otherwise the variable stays unattributed; if it looks like a connection
  setting and has no local default, the files reading it point at `unknown`.

A vendor word in a name only narrows candidates found by 1 and 2. It never attributes alone.

A provider named only by prose (rule 2), for a setting whose name names no provider (DATABASE_URL), is
kept as a candidate, not a use: the code shows a generic client, and only the documents say who is
behind it. It becomes a use when the code itself names the provider (its hostname or its SDK, anywhere
in the repository), or a default value points at the provider. Until then the edge carries `candidate`,
the reason, and every query and page counts it apart from what the code confirms.

A setting named after the product itself (LEVELANG_BACKEND_URL in a levelang repository) points at
the product's own parts. A provider merely mentioned in a comment near it is not taken as its
target; a provider's hostname still is.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .repo import LOOPBACK_IN_TEXT, RepoFacts
from .seed import Seed

UNKNOWN = "unknown"
DOWNLOAD_WORD = re.compile(r"\bdownload", re.IGNORECASE)
# Only a connection setting can point at a provider by itself. A switch or a model name whose
# comment happens to mention a provider is not evidence that the code reading it talks to that provider.
CONNECTION_SUFFIXES = ("_URL", "_URI", "_DSN", "_HOST", "_ENDPOINT", "_KEY", "_TOKEN", "_SECRET", "_PASSWORD",
                       "_BOOTSTRAP_SERVERS")


@dataclass
class Attribution:
    var: str
    service: str
    confidence: str
    basis: str
    alt_local: str | None = None
    candidate: str | None = None  # why this is only a candidate (documented, not confirmed), or None for a use

    @property
    def mode(self) -> tuple[str, str]:
        """A setting is something the code reads to reach a service, so a call, unless the very line
        that ties it to the provider says it is a download."""
        if DOWNLOAD_WORD.search(self.basis):
            return "download", "the line that names the provider calls it a download"
        return "call", "a setting the code reads to reach the service"


def attribute_env(facts: RepoFacts, seed: Seed) -> tuple[list[Attribution], list[str]]:
    """Returns the attributions and a list of notes about what could not be decided."""
    notes: list[str] = []
    out: list[Attribution] = []
    code_evidence: dict[str, str] = {}
    for hit in sorted(facts.hits, key=lambda h: (h.file, h.line)):
        code_evidence.setdefault(hit.service, f"{hit.file}:{hit.line} ({hit.via})")

    read_in_code = {name for _, _, name in facts.env_uses}
    decls_by_name: dict[str, list] = {}
    for decl in facts.env_decls:
        decls_by_name.setdefault(decl.name, []).append(decl)

    product = facts.name.lower().replace("_", "-").split("-")[0]
    if len(product) < 5 or seed.is_vendor_word(product):
        product = None

    for name in sorted(read_in_code | set(decls_by_name)):
        decls = decls_by_name.get(name, [])
        own_setting = product is not None and product in name.lower().split("_")
        mentioned = seed.named_by_host if own_setting else seed.mentioned
        candidates: dict[str, tuple[str, str]] = {}  # service -> (confidence, basis)
        alt_local = None
        for decl in decls:
            if decl.value_host and (svc := seed.by_host(decl.value_host)):
                candidates[svc.name] = ("high", f"{decl.file}:{decl.line}: default value points at {decl.value_host}")
            if decl.loopback:
                alt_local = alt_local or f"{decl.file}:{decl.line}: default value points at this machine"
            for line, text in decl.comments:
                for svc in mentioned(text):
                    if not _said_of_another(text, name, svc.name, seed):
                        candidates.setdefault(svc.name, ("medium", f"{decl.file}:{line}: {text}"))
                if LOOPBACK_IN_TEXT.search(text):
                    alt_local = alt_local or f"{decl.file}:{line}: {text}"
        for file, line, text in facts.doc_lines:
            if name in text and _names_variable(text, name):
                for svc in mentioned(text):
                    if not _said_of_another(text, name, svc.name, seed):
                        candidates.setdefault(svc.name, ("medium", f"{file}:{line}: {text}"))

        own, same_vendor = seed.by_name_tokens(name)
        generic = False
        if own:
            # The name carries a vendor's word: keep only that vendor's candidates. First the services
            # the word itself names, then code evidence for them, then the vendor's other services.
            picked = {s: c for s, c in candidates.items() if s in own}
            if not picked:
                picked = {
                    s: ("medium", f"name carries the vendor's word, and code confirms it: {code_evidence[s]}")
                    for s in sorted(own) if s in code_evidence
                }
            if not picked:
                picked = {s: c for s, c in candidates.items() if s in same_vendor}
        elif name.endswith(CONNECTION_SUFFIXES):
            # Several services named together are usually one chain (gateway -> host -> model):
            # the code talks to the head of it. Unrelated services named together stay undecided.
            heads = [s for s in candidates if not any(s in seed.downstream(o) for o in candidates if o != s)]
            picked = {heads[0]: candidates[heads[0]]} if len(heads) == 1 else {}
            generic = True
            if len(heads) > 1:
                notes.append(f"{name}: comments name {', '.join(sorted(heads))}; not decided by rules")
        else:
            picked = {}

        for service, (confidence, basis) in sorted(picked.items()):
            hosted = seed.services[service].kind == "hosted"
            candidate = None
            if generic and confidence != "high" and service not in code_evidence:
                candidate = (f"documented, not confirmed: {basis.split(': ', 1)[0]} is the only line that names {service}; "
                             f"{name} names no provider, and nothing in the code is {service}'s (no import, no address)")
            out.append(Attribution(name, service, confidence, basis, alt_local if hosted else None, candidate))
        if not picked and name in read_in_code and name.endswith(CONNECTION_SUFFIXES) and not alt_local:
            where = f"{decls[0].file}:{decls[0].line}" if decls else "no example file or doc names it"
            out.append(Attribution(name, UNKNOWN, "none", f"connection setting with no evidence of who is behind it ({where})"))
    return out, notes


SETTING_NAME = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")


def _said_of_another(text: str, name: str, service: str, seed: Seed) -> bool:
    """A line that names a provider next to another setting carrying that provider's word is about
    that setting ("put X_KEY and, for the Gradium legs, GRADIUM_KEY"), not about this one."""
    return any(other != name and service in seed.by_name_tokens(other)[0] for other in SETTING_NAME.findall(text))


def _names_variable(text: str, name: str) -> bool:
    i = text.find(name)
    while i >= 0:
        before = text[i - 1] if i else " "
        after = text[i + len(name)] if i + len(name) < len(text) else " "
        if not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_"):
            return True
        i = text.find(name, i + 1)
    return False


def uses_edges(facts: RepoFacts, attributions: list[Attribution], seed: Seed) -> list[dict]:
    """One edge per (file, service, via): the first line where the evidence appears."""
    edges: dict[tuple[str, str, str], dict] = {}
    for hit in sorted(facts.hits, key=lambda h: (h.file, h.line)):
        basis = "hostname written in the code" if hit.via.startswith("host ") else "SDK import"
        edge = edges.setdefault((hit.file, hit.service, hit.via), {
            "file": hit.file, "service": hit.service, "via": hit.via, "direct": True,
            "evidence": f"{hit.file}:{hit.line}", "basis": basis, "confidence": "high", "alt_local": None,
            "mode": hit.mode, "mode_basis": f"{hit.why} ({hit.file}:{hit.line})", "candidate": None,
        })
        # One edge can stand for several lines. If any of them is a call, the file calls the service.
        if hit.mode == "call" and edge["mode"] == "download":
            edge.update(mode="call", mode_basis=f"{hit.why} ({hit.file}:{hit.line})")
    by_var: dict[str, list[Attribution]] = {}
    for a in attributions:
        by_var.setdefault(a.var, []).append(a)
    for file, line, name in sorted(facts.env_uses):
        for a in by_var.get(name, []):
            edges.setdefault((file, a.service, f"env {name}"), {
                "file": file, "service": a.service, "via": f"env {name}", "direct": True,
                "evidence": f"{file}:{line}", "basis": a.basis, "confidence": a.confidence, "alt_local": a.alt_local,
                "mode": a.mode[0], "mode_basis": a.mode[1], "candidate": a.candidate,
            })
    # An SDK reads its vendor's variables itself (LANGFUSE_BASE_URL is never read by our code, the
    # langfuse SDK reads it). So a file importing the SDK also reaches whatever those variables select.
    linked = {(file, service) for file, service, _ in edges}
    for a in sorted(attributions, key=lambda a: (a.var, a.service)):
        if a.service not in seed.services:
            continue
        # The SDK must be the attributed service's own: the two share a vendor word. (EXPO_PUBLIC_SUPABASE_URL
        # carries Expo's word too, but an Expo import does not read Supabase's settings.)
        family = set(seed.services[a.service].tokens)
        own = {s for s in seed.by_name_tokens(a.var)[0] if family & set(seed.services[s].tokens)}
        for hit in sorted(facts.hits, key=lambda h: (h.file, h.line)):
            if hit.via.startswith("import ") and hit.service in own and (hit.file, a.service) not in linked:
                linked.add((hit.file, a.service))
                via = f"env {a.var} (read by the SDK: {hit.via})"
                edges[(hit.file, a.service, via)] = {
                    "file": hit.file, "service": a.service, "via": via, "direct": True,
                    "evidence": f"{hit.file}:{hit.line}", "basis": a.basis, "confidence": a.confidence, "alt_local": a.alt_local,
                    "mode": a.mode[0], "mode_basis": a.mode[1], "candidate": a.candidate,
                }
    return list(edges.values())
