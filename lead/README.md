# lead: grow a store from one lead

An agent starts with provider knowledge (the seed table) and one lead, and grows the graph itself.
The agent chooses what to follow next; code does every read and every check. The agent never writes
Cypher and never writes to the store directly.

    uv run python -m lead start <kind> <value> [--store grown.live] [--journal runs/<name>.jsonl] [--folder <dir>]
    uv run python -m lead frontier [--store grown.live] [--json] [--all]
    uv run python -m lead follow <frontier-id> [--store grown.live]
    uv run python -m lead trail <name> [--store grown.live]
    uv run python -m lead replay runs/<name>.jsonl --store <another store>
    uv run python -m lead auto [--store grown.live] [--budget 12] [--model mistral-medium-latest] [--stand-in <journal>]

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

Kinds: `repo` (the name of a directory on disk under `demo-repos/` or `fixtures/*/`), `host` (a domain
or hostname) and `github` (a public GitHub owner, `owner/repo`, or `github.com/owner/repo`; nothing else is
accepted). Empties the store, loads the seed and nothing else, records the lead as move `m0`. Refuses
if the journal file already exists (pass `--force` to start it over). `--journal` defaults to
`runs/<value>.jsonl`.

`--folder <dir>` gives the run a folder of its own, and a `github` run always has one (default: the journal's
path without `.jsonl`, so `runs/beverage/`, git-ignored). Repositories downloaded from GitHub go into its
`repos/`, and new public DNS reads into its `reads/dns/`. The run then looks only there and in `fixtures/`, never
in `demo-repos/` or `account/snapshots/`, exactly as an investigation does (`investigations.py`). `m0` records the
folder, so `frontier`, `follow` and `replay` find it again. A folder that already holds a run's downloads or reads
is refused unless `--force` is given, which empties its `repos/` and `reads/`. Without `--folder`, a `repo` or
`host` run reads only saved files, as before.

A `github` lead asks GitHub when it starts. For `owner/repo`: that the repository is public and at most 50 MB
by GitHub's count. For an owner: its public repositories, leaving out forks and archived ones, the 20 most
recently pushed (from the 100 most recently pushed GitHub returns). That listing goes into `m0`, so neither the
frontier nor a replay asks again. `GITHUB_TOKEN` is read from the shell if it is set. It is sent to
api.github.com only and never printed or written. Without it, GitHub allows 60 API calls an hour from the address,
and `start` and `follow` say so. Listing an owner takes one call, and downloading a repository two.

    uv run python -m lead start github beverage --store grown.live

    started runs/beverage.jsonl: the lead is the GitHub owner beverage
    GitHub lists 47 public repositories of beverage; 18 are on the frontier (left out: 29 forks, 0 archived; at most the 20 most recently pushed are kept)
    the run's folder is runs/beverage: repositories are downloaded into its repos/ when followed, and new public DNS reads are saved into its reads/dns/
    note: no GitHub token was given, so GitHub allows 60 API calls an hour from this address (listing an owner takes 1 call, downloading a repository 2); a token lifts that to 5,000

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
account or host entry (null on a host entry when following it makes a new read), `projects` on a Vercel account entry,
`question_kind` and `status` on a question, and `github` (`owner/name`) and `order` (its place in the owner's listing) on a
repository from GitHub.

`follow: false` means `lead follow` will refuse it: `command` is what to run instead (the `memory` commands for
a question) or null (no read is held; nothing is cloned). `searched: true` means the move was already made
and found nothing: the entry stays listed, below everything unsearched, and is refused if followed again.
A question that nothing found so far rests on (a seed question about a provider the run has not reached) is
left off; `--all` lists those and the closed ones.

| kind | id | why it is on the frontier | move |
|---|---|---|---|
| `repo` | `repo:<name>` | the lead names it, or an account read shows a project or app built from it; it must be on disk | `scan-repo` |
| `repo` | `repo:<owner>/<name>` | a `github` lead names it, or GitHub listed it among the owner's repositories; downloaded only when followed. One over 50 MB by GitHub's count is listed with `follow: false` | `scan-repo` |
| `app` | `app:<name>` | a scanned file names `<name>.fly.dev` and no scanned repository deploys that app | `find-app` |
| `zone` | `zone:<domain>` | the lead is in this domain, or an app or project in a folded-in account holds a name in it | `read-zone` when a saved DNS read of that zone is held; otherwise `follow: false`, "no read of this zone is held" |
| `account` | `account:<cloud>:<org>` | a saved read is held and something in the graph points into it: a declared or called app of that name, a hostname of a folded-in zone that a project or app lists, a project built from a repository in the graph | `read-account` |
| `host` | `host:<name>` | a scanned file outside tests and probes writes the hostname for a hosted service, or it is a name in a folded-in zone, and a saved public DNS read of it is held under `resolve/reads/`. A hostname with no saved read is not listed. In a run with a folder, every such public hostname is listed, and the lead's own hostname too: following one with no saved read makes a new read | `resolve-host` |
| `question` | `question:<qid>` | an open question in the run's memory that at least one file rests on | `memory` (not followed by `lead`) |

Ranking: entries not yet searched first; then `repo`, `app`, `zone`, `account`, `host`, `question`; within a kind by
how much rests on the entry (the files that name it and the files behind those through imports, tests and
probes set aside), then by place in an owner's listing (most recently pushed first), then by id. A question already searched (`memory looked`) says so and comes after the unsearched.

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

A repository from GitHub (from `start github beverage`, a real run of 9 December, paths shortened):

    m1 scan-repo beverage/sovereign-stack
      downloaded github.com/beverage/sovereign-stack at commit 6438a177d543 into runs/beverage/repos/sovereign-stack: 209 files, 3.6 MB unpacked; nothing in it was installed, built or run
      left out: file over 1 MB (1)
      scanned sovereign-stack at runs/beverage/repos/sovereign-stack (read as data; nothing in it was run)
      added: 1 repository (sovereign-stack); 25 services now reached (...); 112 files; 1 package; open questions 7 -> 27
      graph: 138 -> 317 nodes, 123 -> 579 relationships

A hostname with no saved read, in a run with a folder (the same run):

    m2 resolve-host ip-ranges.amazonaws.com
      made a public DNS read of ip-ranges.amazonaws.com: public DNS over HTTPS (dns.google JSON API), asked with no client subnet, read 2026-12-09; saved to runs/beverage/reads/dns/ip-ranges.amazonaws.com.json
      it shows: ip-ranges.amazonaws.com via d3mduebighmd0u.cloudfront.net: fronted by Amazon (2026-12-09)
      added: 1 public DNS read (ip-ranges.amazonaws.com)
      graph: 317 -> 319 nodes, 579 -> 584 relationships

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
  For a repository from GitHub it first downloads it into the run's `repos/` (`github.py`), in this order:
  its size from the API (over 50 MB is refused); `GET /repos/{owner}/{repo}/tarball`, following a redirect
  only to codeload.github.com; the archive unpacked as a stream with `tarfile`'s data filter, leaving out
  links, absolute paths, paths with `..`, special files, `.git` and every file over 1 MB; unpacking stops at
  20,000 files or 256 MB and says so; the download gives up after 60 seconds or past 256 MB and keeps nothing.
  A repository whose name is already on disk elsewhere in the run's World (a fixture) is refused, since two of
  one name cannot be told apart.
- `find-app`: parses the Fly deploy files of every repository on disk for one that declares the app, and scans
  it when exactly one repository does. Otherwise it records that the search was made and what it found. In a run
  with a folder, "on disk" is `fixtures/` and the repositories the run downloaded. For an owner lead, the entry
  says when the owner's listing holds a repository of the app's name.
- `read-zone`: folds in the saved DNS read of that one zone from `account/snapshots/` (or, for the constructed
  example, `fixtures/accounts/`), with the date of the read. Other zones in the same saved read stay out until something leads to them.
- `read-account`: folds in a saved read, with its date. A Fly.io read is folded in whole (it lists one
  organisation). A Vercel read is folded in project by project: only the projects something in the graph
  leads to. The entry comes back when something leads to another project of the same team.
- `resolve-host`: folds in the saved public DNS read of that one hostname from `resolve/reads/`, with its
  date: who fronts it, the cloud region it answered from, or who holds its address, each as DNS evidence
  and never as a region the code states (see "A third source: public DNS" in `docs/REFERENCE.md`). In a run
  with a folder, when no read of it is saved there, it makes one (`resolve.read`), saves it into the folder's
  `reads/dns/`, and folds that in. Only a public hostname is read: not an address, and nothing under
  `.example`, `.test`, `.invalid`, `.localhost`, `.local`, `.internal`, `.onion` or `.arpa`.

No move makes a new account read. Outside a run with a folder, no move makes a new DNS read either
(`uv run python -m resolve <host>` makes one, outside the loop). From `start host afterflow.stream` the route
is `zone:afterflow.stream`, `account:vercel:39fc4845`, `repo:par-hack-game`.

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

### auto

Lets a Mistral model choose up to `--budget` moves (default 12), with four tools: `frontier()`,
`follow(entry_id, reason)`, `trail(name)` and `read_cypher(statement)`. Code makes each move and its check,
as for `follow`; the model only chooses. `read_cypher` is read-only, 5 seconds, 50 rows, 8,000 characters,
with no `CALL`, `LOAD CSV` or `USE`. A look costs one of the run's model calls (three per move), so the run
ends. Each move records who chose it, its reason and the tokens of that turn (see the journal, below).

Needs `MISTRAL_API_KEY` in the shell; the key is sent to api.mistral.ai only. `--stand-in <journal>` uses no
model: it follows a recorded run's moves in order, to try the loop without a key, and says so.

    uv run python -m lead auto --store grown.live --stand-in runs/praxanto-domain.jsonl
    the agent: stand-in replaying praxanto-domain.jsonl (not a model); up to 12 moves in grown.live. ...
      m1 zone:praxanto.example
          because: The recorded run made move 1 here.
      ...
    stopped: nothing is left on the frontier to follow. 11 moves, 0 tokens; the graph went from 138 to 246 nodes.

The same loop runs behind "Let the agent choose" on an investigation's page (`serve.py --data`).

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

A run with a folder records it in `m0` (`folder`, and `live` when it makes new DNS reads). A `github` owner lead
records the listing it started from, and a repository downloaded from GitHub records what was downloaded: the
repository, the commit, when, and what was unpacked and left out. A token is never in the journal.

    {"op": "lead", "id": "m0", "kind": "github", "value": "beverage", "folder": "runs/beverage", "live": true,
     "listed": [{"name": "sovereign-stack", "pushed": "2026-12-09", "size_kb": 12345}, ...],
     "listing": {"seen": 47, "forks": 29, "archived": 0}, "on": "2026-12-09"}
    {"op": "move", "id": "m1", "move": "scan-repo", "target": "beverage/sovereign-stack", "path": "runs/beverage/repos/sovereign-stack",
     "github": {"repo": "beverage/sovereign-stack", "commit": "6438a177d543057df228efcf1a5035fd49324472", "branch": "main",
                "downloaded": "2026-12-09T17:48:28+00:00", "size_kb": 12345, "files": 209, "bytes": 3624488,
                "left_out": {"file over 1 MB": 1}, "stopped": null}, ...}
    {"op": "move", "id": "m2", "move": "resolve-host", "target": "ip-ranges.amazonaws.com", "snapshot": "ip-ranges.amazonaws.com.json",
     "read": "2026-12-09", "new_read": true, ...}

A move records who chose it, when that is known: a person who clicked Follow on the page, or the agent
(`python -m lead auto`, or "Let the agent choose" on the page), with the model, its one-sentence reason and the
tokens that turn used. A move made with `lead follow` on the command line records nothing here.

    {"op": "move", "id": "m3", ..., "chosen_by": {"by": "agent", "model": "mistral-medium-latest",
     "reason": "The web app's repository is where its providers are named.", "tokens": 2817}}
    {"op": "move", "id": "m4", ..., "chosen_by": {"by": "person", "how": "Follow on the page"}}

A replay reads the downloaded files and saved reads where the run put them, and never touches the network. If a
downloaded repository is gone, the replay is refused and says which commit it needs.

The memory's own lines (`open`, `fact`, `look`, `says`) are appended to the same file by `memory`.

## Provenance in the graph

Small on purpose. Everything a move brought in hangs off the move, and every move hangs off the one
whose finding put it on the frontier, back to the lead:

    (:Move {id, n, kind, target, frontier, why, evidence, on, found, nothing, journal,
            chosen_by, chosen_reason, chosen_tokens})
        kind: 'lead' for m0 (then lead_kind, lead_value), else scan-repo | find-app | read-zone | read-account | resolve-host
        nothing: true when the move searched and found nothing
        chosen_by: the model that chose the move, or 'person'; null when not recorded
        m0 of a run with a folder: folder, live; of a github owner lead: listed, listed_pushed, listed_kb (the listing)
        a download from GitHub: github (owner/name), commit
    (:Repo {url, commit, downloaded})                set from the journal for a repository downloaded from GitHub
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

- Without a folder, repositories are found only among those already on disk under `demo-repos/` and `fixtures/*/`,
  and nothing is downloaded. With one, public GitHub repositories are downloaded into it, only when an entry is
  followed, and only from github.com. Private repositories are never read.
- Account reads are only ever saved files. Without a folder, DNS reads are only ever the saved files in
  `resolve/reads/`; with one, a new public DNS read is made when a hostname with none saved is followed.
- A repository downloaded from GitHub is its default branch as it stood when it was followed. Files over 1 MB
  are left out of it, and the scan says so; a download that stopped at 20,000 files or 256 MB covers part of it.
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

`start github` and live DNS reads (added on 2026-12-09, step A2 of `docs/plans/hosted-accounts.md`): `start github
beverage` listed 18 repositories live, `follow repo:beverage/sovereign-stack` downloaded commit 6438a177d543 (209
files, one over 1 MB left out), `follow host:ip-ranges.amazonaws.com` made and saved a new public DNS read, and a
replay with the network blocked gave the same counts (319 nodes, 584 relationships). `tests/test_github.py`
checks the name pattern, the unpack limits, the token, an owner grown one repository at a time and live DNS reads,
all with no network.

Known limits: `follow` rebuilds the whole store from the journal (about 3 seconds with levelang-backend in it),
so a live reader sees the graph empty and fill again on every move. `account/stated.json` is not folded in.
Only Fly apps (a `.fly.dev` address) are recognised as called apps.
