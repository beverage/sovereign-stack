# lead: grow a store from one lead

An agent starts with provider knowledge (the seed table) and one lead, and grows the graph itself.
The agent chooses what to follow next; code does every read and every check. The agent never writes
Cypher and never writes to the store directly.

    uv run python -m lead start <kind> <value> [--store grown.live] [--journal runs/<name>.jsonl]
    uv run python -m lead frontier [--store grown.live] [--json] [--all]
    uv run python -m lead follow <frontier-id> [--store grown.live]
    uv run python -m lead trail <name> [--store grown.live]
    uv run python -m lead replay runs/<name>.jsonl --store <another store>

`--store` defaults to `grown.live` everywhere except `replay`, where it is required. A store is a
directory store (git-ignored) that `relate serve --read-only=live` can follow. `stack.rl`, `stack.live`
and `memory/journal.jsonl` are refused as targets.

STATUS (kept current): see the last section, "What works today".

## How a store is built

The journal is the source and the store is what it produces. `follow` checks the move, appends one line
to the run's journal and rebuilds the store from the whole journal: seed, then every repository followed
so far, then every saved account read and DNS zone followed so far, then every public DNS read of a hostname
followed so far, then the run's questions and facts.
`replay` is the same rebuild from the same file, so it gives the same store. The store is emptied in
place, never deleted, so a live reader keeps following.

A grown store holds no workspaces (`workspaces.toml` says which repositories belong together, which is
what the agent is there to find out). It does hold the connector catalogue (`connectors.toml`), which is
provider knowledge. `account/stated.json` (what the owner has said) is not folded in.

## Commands

Every example below is real output from 2026-12-08 (the store path shortened to `grown.live`).

### start

    uv run python -m lead start repo praxanto-web --store grown.live --journal runs/praxanto.jsonl
    uv run python -m lead start host afterflow.stream --store grown.live --journal runs/afterflow.jsonl

Kinds: `repo` (the name of a directory on disk under `demo-repos/` or `fixtures/*/`) and `host` (a domain
or hostname). Empties the store, loads the seed and nothing else, records the lead as move `m0`. Refuses
if the journal file already exists (pass `--force` to start it over). `--journal` defaults to
`runs/<value>.jsonl`.

    started praxanto.jsonl: the lead is the repository praxanto-web
    store grown.live: provider knowledge only (33 organisations, 52 services), 0 repositories
    the frontier has 1 entry: uv run python -m lead frontier --store grown.live

The one entry is the lead itself: `repo:praxanto-web` (move `scan-repo`), or `zone:afterflow.stream` (move `read-zone`).

### frontier

    uv run python -m lead frontier --store grown.live

Read from the graph each time, ranked. Per entry: rank, id, kind; why it is there; its evidence; the move
that follows it. After `follow repo:praxanto-web`:

      1  app:praxanto-gateway  [called app]
         praxanto-web names praxanto-gateway.fly.dev and no scanned repository deploys that app (1 file)
           evidence: praxanto-web packages/api-client/src/index.ts:2 (host praxanto-gateway.fly.dev)
         move: find-app   uv run python -m lead follow app:praxanto-gateway --store grown.live
      2  question:q10  [open question, incorporation]
         Where is Clerk incorporated? The pages read for the seed table do not say. (6 files rest on it)
         move: memory   uv run python -m memory --store grown.live show q10
      3  question:q8  [open question, region]
         Where does Clerk run for praxanto-web? No region is written in the code or config the scan reads. (6 files rest on it)
         move: memory   uv run python -m memory --store grown.live show q8
      4  question:q9  [open question, region]
         Where does Fly.io run for praxanto-web? No region is written in the code or config the scan reads. (6 files rest on it)
         move: memory   uv run python -m memory --store grown.live show q9
    
    4 entries on the frontier of grown.live, 1 that lead can follow now

`--json` prints a list of objects, same order:

    [
     {
      "rank": 1,
      "id": "app:praxanto-gateway",
      "kind": "app",
      "move": "find-app",
      "follow": true,
      "why": "praxanto-web names praxanto-gateway.fly.dev and no scanned repository deploys that app (1 file)",
      "evidence": [
       "praxanto-web packages/api-client/src/index.ts:2 (host praxanto-gateway.fly.dev)"
      ],
      "rests": 6,
      "from": "m1",
      "searched": false,
      "command": "uv run python -m lead follow app:praxanto-gateway --store grown.live"
     ...

Fields: `rank`, `id`, `kind` (repo, app, zone, account, host, question), `move` (scan-repo, find-app, read-zone,
read-account, resolve-host, memory, or null), `follow`, `why`, `evidence` (a list), `rests` (files that rest on it), `from`
(the move whose finding put it there), `searched`, `command`. Also `path` on a repo entry, `snapshot` on a zone,
account or host entry, `projects` on a Vercel account entry, `question_kind` and `status` on a question.

`follow: false` means `lead follow` will refuse it: `command` is what to run instead (the `memory` commands for
a question) or null (no read is held; nothing is cloned). `searched: true` means the move was already made
and found nothing: the entry stays listed, below everything unsearched, and is refused if followed again.
A question that nothing found so far rests on (a seed question about a provider the run has not reached) is
left off; `--all` lists those and the closed ones.

| kind | id | why it is on the frontier | move |
|---|---|---|---|
| `repo` | `repo:<name>` | the lead names it, or an account read shows a project or app built from it; it must be on disk | `scan-repo` |
| `app` | `app:<name>` | a scanned file names `<name>.fly.dev` and no scanned repository deploys that app | `find-app` |
| `zone` | `zone:<domain>` | the lead is in this domain, or an app or project in a folded-in account holds a name in it | `read-zone` when a saved DNS read of that zone is held; otherwise `follow: false`, "no read of this zone is held" |
| `account` | `account:<cloud>:<org>` | a saved read is held and something in the graph points into it: a declared or called app of that name, a hostname of a folded-in zone that a project or app lists, a project built from a repository in the graph | `read-account` |
| `host` | `host:<name>` | a scanned file outside tests and probes writes the hostname for a hosted service, or it is a name in a folded-in zone, and a saved public DNS read of it is held under `resolve/reads/`. A hostname with no saved read is not listed | `resolve-host` |
| `question` | `question:<qid>` | an open question in the run's memory that at least one file rests on | `memory` (not followed by `lead`) |

Ranking: entries not yet searched first; then `repo`, `app`, `zone`, `account`, `host`, `question`; within a kind by
how much rests on the entry (the files that name it and the files behind those through imports, tests and
probes set aside), then by id. A question already searched (`memory looked`) says so and comes after the unsearched.

### follow

    uv run python -m lead follow app:praxanto-gateway --store grown.live

Runs one move with its check, prints what it added, appends one line to the run's journal.

    m2 find-app praxanto-gateway
      searched the deploy files of 24 repositories on disk (demo-repos/*, fixtures/*/*); nothing was run
      found: fixtures/reference-stack/praxanto-gateway/fly.toml:2 declares the Fly app praxanto-gateway
      scanned praxanto-gateway (a constructed example) at fixtures/reference-stack/praxanto-gateway (read as data; nothing in it was run)
      added: 1 repository (praxanto-gateway); 1 call between repositories (praxanto-web -> praxanto-gateway); 6 files
      graph: 160 -> 173 nodes, 165 -> 193 relationships
      frontier: 3 new entries (app:praxanto-assistant, app:praxanto-booking, question:q11)

A hostname with a saved public DNS read (from `start repo move-together`, after `follow repo:move-together`):

    m2 resolve-host api.gradium.ai
      folded in resolve/reads/api.gradium.ai.json: public DNS over HTTPS (dns.google JSON API), asked with no client subnet, read 2026-12-08 (a saved read; no new read was made)
      it shows: api.gradium.ai: address held by Scaleway (per the registry) (2026-12-08)
      added: 1 public DNS read (api.gradium.ai)
      graph: 1078 -> 1080 nodes, 3161 -> 3166 relationships
      frontier: 0 new entries

A search that finds nothing is recorded as a move too:

    m5 find-app staging
      searched the deploy files of 24 repositories on disk (demo-repos/*, fixtures/*/*); nothing was run
      found nothing: no repository on disk declares the Fly app staging (24 searched). Nobody has looked beyond the disk
      added: nothing new in the graph beyond the record of the move
      graph: 1702 -> 1703 nodes, 4126 -> 4128 relationships
      frontier: 0 new entries

Refusals (exit status 1, nothing written), each with its reason:

    refused: app:nope is not on the frontier of grown.live (list it: uv run python -m lead frontier --store grown.live)
    refused: question:q8 is not followed by lead; use: uv run python -m memory --store grown.live show q8
    refused: zone:example.org: the lead names it; no read of this zone is held (the saved reads hold afterflow.stream, levelang.app, praxanto.example)
    refused: app:staging was already searched and no repository on disk declares it: ...
    refused: no repository named 'nope' is on disk under demo-repos/* or fixtures/*/*; nothing is cloned
    refused: stack.live is not written by lead; a grown store is its own directory (default grown.live) and each run has its own journal under runs/

What each move does:

- `scan-repo`: reads the repository at its directory on disk (parsed as data; nothing is run or installed).
- `find-app`: parses the Fly deploy files of every repository on disk for one that declares the app, and scans
  it when exactly one repository does. Otherwise it records that the search was made and what it found.
- `read-zone`: folds in the saved DNS read of that one zone from `account/snapshots/` (or, for the constructed
  example, `fixtures/accounts/`), with the date of the read. Other zones in the same saved read stay out until something leads to them.
- `read-account`: folds in a saved read, with its date. A Fly.io read is folded in whole (it lists one
  organisation). A Vercel read is folded in project by project: only the projects something in the graph
  leads to. The entry comes back when something leads to another project of the same team.
- `resolve-host`: folds in the saved public DNS read of that one hostname from `resolve/reads/`, with its
  date: who fronts it, the cloud region it answered from, or who holds its address, each as DNS evidence
  and never as a region the code states (see "A third source: public DNS" in `docs/REFERENCE.md`).

No move makes a new account read or a new DNS read (`uv run python -m resolve <host>` makes one, outside the loop). From `start host afterflow.stream` the route is `zone:afterflow.stream`,
`account:vercel:39fc4845`, `repo:par-hack-game`.

### trail

    uv run python -m lead trail "Amazon Cognito" --store grown.live

The path from the first lead to a repository, zone, account, service or organisation: which move found
what, on what evidence. Read from the provenance in the graph (below), not from the journal. This run went
gateway, booking, billing and left `app:praxanto-assistant` unfollowed:

    Amazon Cognito is reached from 1 repository:
      praxanto-billing: app/payflows.py:7 (env PAYFLOWS_CLIENT_SECRET) uses Payflows, which leads on to Amazon Cognito  (and 2 more)
    found by these moves, from the first lead:
      m0  lead          the repository praxanto-web
      m1  scan-repo     praxanto-web (a constructed example)  <- m0
          the lead names it; on disk at fixtures/reference-stack/praxanto-web (a constructed example)
      m2  find-app      praxanto-gateway (a constructed example)  <- m1
          praxanto-web names praxanto-gateway.fly.dev and no scanned repository deploys that app (1 file)
          evidence: praxanto-web packages/api-client/src/index.ts:2 (host praxanto-gateway.fly.dev)
          evidence: fixtures/reference-stack/praxanto-gateway/fly.toml:2 declares the Fly app praxanto-gateway
      m3  find-app      praxanto-booking (a constructed example)  <- m2
          praxanto-gateway names praxanto-booking.fly.dev and no scanned repository deploys that app (1 file)
          evidence: praxanto-gateway src/upstreams/booking.ts:1 (env PRAXANTO_BOOKING_URL)
          evidence: fixtures/reference-stack/praxanto-booking/fly.toml:2 declares the Fly app praxanto-booking
      m4  find-app      praxanto-billing (a constructed example)  <- m3
          praxanto-booking names praxanto-billing.fly.dev and no scanned repository deploys that app (1 file)
          evidence: praxanto-booking app/billing_client.py:5 (env PRAXANTO_BILLING_URL)
          evidence: fixtures/reference-stack/praxanto-billing/fly.toml:2 declares the Fly app praxanto-billing

### replay

    uv run python -m lead replay runs/praxanto.jsonl --store runs/praxanto-replay.live

Rebuilds a store from a journal. The journal is read and not written. Prints the node and relationship
counts so two stores can be compared (`relate info --database <store>` prints the same two numbers).

    replayed praxanto.jsonl into replay.live: 4 moves, 4 repositories
    nodes 197, relationships 247

## Open questions in a grown store

The existing `memory` commands work on a grown store when they are given the store. The run's journal is
found from the store itself, so nothing is ever written to `memory/journal.jsonl` for a grown store:

    uv run python -m memory --store grown.live questions
    uv run python -m memory --store grown.live fact q3 --value cloud=fly --value code=cdg --repo praxanto-web --file fly.toml --line 3 --quote 'primary_region = "cdg"'
    uv run python -m memory --store grown.live looked q3 --where README.md --note "..."

## The journal

One JSON object per line, append-only, under `runs/`. The lines `lead` writes:

    {"op": "lead", "id": "m0", "kind": "repo", "value": "praxanto-web", "on": "2026-12-08"}
    {"op": "move", "id": "m1", "move": "scan-repo", "target": "praxanto-web", "frontier": "repo:praxanto-web",
     "from": "m0", "path": "fixtures/reference-stack/praxanto-web", "why": "...", "evidence": ["..."], "on": "2026-12-08"}

The memory's own lines (`open`, `fact`, `look`, `says`) are appended to the same file by `memory`.

## Provenance in the graph

Small on purpose. Everything a move brought in hangs off the move, and every move hangs off the one
whose finding put it on the frontier, back to the lead:

    (:Move {id, n, kind, target, frontier, why, evidence, on, found, nothing, journal})
        kind: 'lead' for m0 (then lead_kind, lead_value), else scan-repo | find-app | read-zone | read-account | resolve-host
        nothing: true when the move searched and found nothing
    (:Move)-[:FROM]->(:Move)                         the earlier move whose finding this one followed
    (:Move)-[:FOUND {evidence}]->(:Repo | :Zone | :Account | :Resolution)
    (:Move)-[:SEARCHED {on, note}]->(:CalledApp)     a search that found no repository on disk

    MATCH p = (:Move {id: 'm0'})<-[:FROM*0..]-(m:Move)-[:FOUND]->(r:Repo {name: $name}) RETURN p

A called app that no scanned repository deploys (new; also written by a plain `python -m scan`):

    (:CalledApp {key: 'fly:<app>', name, host, platform})
    (:File)-[:CALLS_APP {app, via, evidence, basis, confidence, alt_local}]->(:CalledApp)

When a repository that declares the app is scanned, the node goes and the usual
`(:File)-[:CALLS {app}]->(:Repo)` edge is there in its place.

## Limits

- Repositories are found only among those already on disk under `demo-repos/` and `fixtures/*/`. Nothing is cloned.
- Account reads and DNS reads are only ever the saved files in `account/snapshots/` and `resolve/reads/`. No new read is made.
- A constructed example's account reads are in `fixtures/accounts/`. They carry `"constructed": true`, and every reason and piece
  of evidence they produce says "constructed for the Praxanto example; no such account exists". No scan folds them in.
  A read saved again later replaces the file, so a replay after that folds in the newer read; the move keeps the date it saw.
- A repository under `fixtures/` is a constructed example and is labelled as one wherever it is named.
- "Searched and found nothing" means no repository on disk declares it. It does not mean nothing is there.

## What works today

As of 16:28 on 2026-12-08, all five commands and all four moves work and were checked on scratch stores:

- `start repo praxanto-web`, then `repo:praxanto-web` and each `app:` entry: five moves reach praxanto-gateway,
  praxanto-assistant, praxanto-booking and praxanto-billing; `queries.py --store grown.live --only what-if --org Amazon`
  then prints the chain through four services to Payflows, Amazon Cognito and Amazon.
- `start host afterflow.stream`: three moves reach Cloudflare in front, the Vercel project and par-hack-game.
- `start repo levelang-mcp-app`: the Fly.io read, the levelang.app zone, levelang-backend, and a fruitless search (`app:staging`).
- `replay` of each journal gives the same node and relationship counts as the store it came from.
- `resolve-host` (added late on 2026-12-08): from `start repo move-together`, `host:api.gradium.ai` and
  `host:u.expo.dev` were followed, `trail api.gradium.ai` printed the path, and the replay gave the same
  counts (1,082 nodes, 3,171 relationships).
- `memory --store grown.live fact`, `says`, `looked` and `ask` write to the run's journal, never to `memory/journal.jsonl`.

Known limits: `follow` rebuilds the whole store from the journal (about 3 seconds with levelang-backend in it),
so a live reader sees the graph empty and fill again on every move. `account/stated.json` is not folded in.
Only Fly apps (a `.fly.dev` address) are recognised as called apps.
