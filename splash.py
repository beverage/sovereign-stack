"""The splash page, /welcome: one map with a horizon drawn across it, and the offer under the line.

The map is drawn from a saved composite, splash.data.json, of three stacks:

    Praxanto   a constructed example, grown here as a simulated workspace: every connector attached (GitHub,
               Cloudflare, AWS, Fly.io, Vercel) and every entry of the frontier followed, with the lead's own moves
    Flanova    a constructed example, as the committed store scanned it
    Levelang   a real project, as the committed store scanned it and read its accounts

Nothing in it is typed in by hand: every pin, line and number on the page is drawn from that data by
splash.template.html, with the same model the Where it runs view uses. To make it again:

    uv run python splash.py

With no saved composite the page draws the store serve.py is serving, whole.
"""
from __future__ import annotations

import datetime
import json
import shutil
import sys
import tempfile
from pathlib import Path

import relate

HERE = Path(__file__).resolve().parent
MARKER = "/*DATA:splash*/null"
SAVED = HERE / "splash.data.json"
OUTLINE = HERE / "seed" / "world-110m.json"
QUESTION = ("id", "kind", "status", "text", "repo", "subject")  # what the page shows of a question

KNOWN = ("places", "orgs", "services", "region_set", "names")  # provider knowledge: every store loads the same
BY_REPO = ("uses", "deploys", "dns", "documents")              # keyed "repository|service"
ROWS = ("assets", "zones", "held")
# What the composite takes from the committed store: these workspaces of it (workspaces.toml).
SCANNED = ("reference-stack-b", "levelang")
SIMULATED = "praxanto"


def counts(store: Path) -> dict:
    """How many nodes and relationships the store holds."""
    conn = relate.connect(str(store), read_only=True)
    try:
        one = lambda query: conn.execute(query).fetchall()[0]["n"]
        return {"nodes": one("MATCH (n) RETURN count(n) AS n"), "relationships": one("MATCH ()-[r]->() RETURN count(r) AS n")}
    finally:
        conn.close()


# ---- the composite

def _services(where: dict) -> set[str]:
    return {row["service"] for rows in ROWS for row in where[rows]}


def part(where: dict, questions: list[dict], key: str) -> tuple[dict, list[dict]]:
    """What one workspace of a scanned store holds: its repositories, accounts and zones, and the questions about them."""
    ws = next(w for w in where["workspaces"]["workspaces"] if w["key"] == key)
    repos, accounts, zones = set(ws["repos"]), {a["key"] for a in ws.get("accounts", [])}, set(ws.get("zones", []))
    mine = lambda d: {k: v for k, v in d.items() if k.split("|")[0] in repos}
    out = {**where, "repos": [r for r in where["repos"] if r["name"] in repos], "assets": [a for a in where["assets"] if a["repo"] in repos],
           "zones": [z for z in where["zones"] if z["zone"] in zones], "held": [h for h in where["held"] if h["account"] in accounts],
           **{k: mine(where[k]) for k in BY_REPO},
           "workspaces": [{"key": ws["key"], "name": ws["name"], "constructed": ws["constructed"], "simulated": False,
                           "repos": ws["repos"], "accounts": ws.get("accounts", []), "zones": ws.get("zones", [])}]}
    used = _services(out)
    return out, [q for q in questions if q.get("repo") in repos or (not q.get("repo") and q.get("subject") in used)]


def whole(where: dict, questions: list[dict], key: str, name: str) -> tuple[dict, list[dict]]:
    """All of a simulated workspace's store, as one workspace: a lead's store names no workspace, only what the run reached."""
    loose = where["workspaces"]["unassigned"]
    accounts = loose["accounts"] + [{k: s[k] for k in ("key", "service", "org")} for s in where["workspaces"].get("split", [])]
    return {**where, "workspaces": [{"key": key, "name": name, "constructed": True, "simulated": True, "repos": loose["repos"],
                                     "accounts": accounts, "zones": [z["name"] for z in loose["zones"]]}]}, list(questions)


def compose(parts: list[tuple[dict, list[dict]]]) -> dict:
    """One map's data from several: rows side by side, provider knowledge once. A question two stores both ask is kept once.

    The world's outline is left out (page() adds it), and so are the questions' ids, which count within one store.
    """
    first = parts[0][0]
    where = {"generated": max(w["generated"] for w, _ in parts), "eu": first["eu"], "repos": [], "workspaces": {"workspaces": []},
             **{k: {} for k in KNOWN + BY_REPO}, **{k: [] for k in ROWS}}
    questions, asked = [], set()
    for w, qs in parts:
        clash = {r["name"] for r in where["repos"]} & {r["name"] for r in w["repos"]}
        assert not clash, f"two parts of the composite both hold {sorted(clash)}"
        where["repos"] += w["repos"]
        where["workspaces"]["workspaces"] += w["workspaces"]
        for k in KNOWN + BY_REPO:
            where[k].update(w[k])
        for k in ROWS:
            where[k] += w[k]
        for q in qs:
            if q["text"] not in asked:
                asked.add(q["text"])
                questions.append({**{k: q.get(k) for k in QUESTION}, "id": None})
    return {"where": where, "questions": questions}


def grow(folder: Path, name: str = SIMULATED) -> tuple[Path, list[str]]:
    """A simulated workspace with every connector attached and every entry of its frontier followed. Returns its store and the moves made."""
    import investigations
    import lead

    owner = "splash"
    meta = investigations.start_sim(folder, owner, name)
    for c in investigations.connectors(folder, owner, meta["id"]):
        investigations.attach(folder, owner, meta["id"], c["provider"])
    found, made = investigations.get(folder, owner, meta["id"]), []
    store, world = investigations.store_of(*found), investigations.world(found[0])
    while True:
        ahead = [e for e in lead.frontier(store, world=world) if e.get("follow") and e["id"] not in made]
        if not ahead:
            return store, made
        investigations.follow(folder, owner, meta["id"], ahead[0]["id"])
        made.append(ahead[0]["id"])


def build(store: Path = HERE / "stack.rl", out: Path = SAVED) -> dict:
    """Grow the simulated workspace, take the scanned workspaces from `store`, and save the composite."""
    import blast
    import map as map_page
    import sim

    def read(path: Path) -> tuple[dict, list[dict]]:
        conn = relate.connect(str(path), read_only=True)
        try:
            where = map_page.collect(conn, OUTLINE)
        finally:
            conn.close()
        return where, blast.build(path, datetime.date.today().isoformat())["questions"]

    folder = Path(tempfile.mkdtemp(prefix="splash-"))
    try:
        grown, moves = grow(folder)
        parts = [whole(*read(grown), SIMULATED, sim.scenario(SIMULATED)["title"])]
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    scanned = read(store)
    parts += [part(*scanned, key) for key in SCANNED]
    data = compose(parts)
    data["made"] = {"on": datetime.date.today().isoformat(), "how": "uv run python splash.py", "moves": moves}
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return data


# ---- the page

def page(where: dict | None, questions: list[dict], totals: dict | None, lead: bool, saved: Path = SAVED) -> bytes:
    """The page with its data baked in. `where` and `questions` are the served store's, and `totals` its two counts.

    The map is drawn from the saved composite when there is one, and from the served store otherwise. Either way the
    page says what the served store holds. `lead` says whether this server starts investigations (serve.py --data):
    the page then offers its field for a lead, and otherwise a way into the map.
    """
    held = None
    if where and totals:
        held = {**totals, "repos": len(where["repos"]), "orgs": len(where["orgs"]), "questions": len(questions),
                "open": sum(1 for q in questions if q.get("status") == "open")}
    if saved.exists():
        import map as map_page

        drawn = json.loads(saved.read_text(encoding="utf-8"))
        where, questions = {**drawn["where"], "world": map_page.world_outline(OUTLINE)}, drawn["questions"]
    data = {"where": where, "questions": [{k: q.get(k) for k in QUESTION} for q in questions], "counts": held, "lead": lead}
    template = (HERE / "splash.template.html").read_text(encoding="utf-8")
    assert template.count(MARKER) == 1, f"splash.template.html should hold {MARKER} once"
    # "</" is escaped so that no text from a scanned repository can close the script element.
    return template.replace(MARKER, json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")).encode("utf-8")


if __name__ == "__main__":
    made = build()
    names = [w["name"] for w in made["where"]["workspaces"]["workspaces"]]
    print(f"{SAVED.name}: {', '.join(names)}; {len(made['where']['repos'])} repositories, {len(made['made']['moves'])} moves in the simulated workspace, "
          f"{len(made['questions'])} questions", file=sys.stderr)
