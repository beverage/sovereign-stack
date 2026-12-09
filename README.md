# sovereign-stack

**If a provider became unavailable tomorrow: what breaks, how deep does it go, and who controls it?**

Give an agent one lead, a repository or a domain. It builds a graph from your code to the companies
behind it, with evidence on every edge, and tells you where nobody has looked yet.

![What breaks if Amazon goes dark: three repositories reach it through a gateway, a payment provider and a database](docs/img/what-breaks-praxanto.png)

*Nothing in these three services imports anything from Amazon. They call a French AI gateway, a French
payment provider and a database. The graph follows each one to what stands behind it, and marks with a
"?" every hop where the evidence runs out. (Praxanto is a constructed example, written for this
project; the same store holds 15 real repositories.)*

Built on [Relate](https://relatedb.ai), embedded, for the AI Tinkerers × Neo4j Builders Day (Paris,
8 December 2026) and the Relate global hackathon.

## An agent grows the graph from one lead

The agent starts with a store that knows about providers and nothing about you. The graph's own open
ends are its to-do list: a repository it has not read, an app the code calls that nobody deploys, a
DNS zone, an account, an open question.

![One lead, then a loop: the frontier lists what the graph leaves open, the agent picks one entry, code makes the move and checks the evidence, the journal records it, the store is rebuilt, and its open ends are the next frontier](docs/img/agent-loop.svg)

The agent chooses; code does every read and every check. The agent can read the graph, never writes to it, and cannot
assert a fact: a fact enters the graph only when code has found the quoted line in the file.

The prompt, in full:

> Follow agent/stack-scout/SKILL.md. The lead is the repository praxanto-web. Your budget is eight
> moves. Before each move, say which frontier entry you chose and why. When you stop, say where nobody
> has looked.

From that one repository the agent found the gateway it calls, then the two services behind the
gateway, then the billing service behind one of those. Five moves, five repositories, and the chain to
Amazon in the picture above.

Every move is a node in the graph, linked to the move it followed and to what it found. So "how do you
know about Amazon?" is a graph query, not a recollection:

```
m0  lead       the repository praxanto-web
m1  scan-repo  praxanto-web  <- m0
m2  find-app   praxanto-gateway  <- m1
    praxanto-web names praxanto-gateway.fly.dev and no scanned repository deploys that app
    evidence: praxanto-web packages/api-client/src/index.ts:2
m3  find-app   praxanto-assistant  <- m2
m4  find-app   praxanto-booking  <- m2
m5  find-app   praxanto-billing  <- m4
    evidence: praxanto-booking app/billing_client.py:5 (env PRAXANTO_BILLING_URL)
```

The page lists the same moves as they are made:

<p align="center"><img src="docs/img/agent-moves.png" width="440" alt="The page lists the agent's moves as they are made, each with the move it followed and what it found" /></p>

**Scored against a full scan.** The committed store is the answer key. From one lead and 5 moves, the
agent's store holds **79 of the 89** things the full scan holds for that stack. It names what it
missed, and all of it traces to one service that no file calls and the email provider only that
service uses. From the domain
`afterflow.stream` (a real one), 3 moves reach **30 of 30**: the DNS zone, then the hosting account
behind it, then the repository that account deploys.

**Replayable.** A run is its journal. `lead replay` rebuilds the same store in under a second with no
model, so every recorded run in [`runs/`](runs/) can be checked.

**Honest about its limits.** In the recorded runs the agent closed no open question: it searched each
repository, found nothing that states the answer, and recorded the search so it is never repeated. The
agent reads only what is on disk and the account reads saved today. It makes no new account read,
clones nothing, and reads no web page yet.

## One stack, three lenses

Where a dependency runs, who you sign with, and who controls it are three different questions with
three different answers.

<table>
<tr>
<th width="50%">Runs in</th>
<th width="50%">Controlled by</th>
</tr>
<tr>
<td><img src="docs/img/map-praxanto.png" alt="Every dependency with a region written in the code runs in Paris or Frankfurt" /></td>
<td><img src="docs/img/map-controlled-by.png" alt="The same dependencies by where the group parent is incorporated: lines run from Europe to the United States and Singapore" /></td>
</tr>
<tr>
<td>Every region the code writes down is in Paris or Frankfurt. Eight dependencies state no region and sit on the shelf below the map, not placed by guess, grouped by who decides where they run: five the customer picks, two the provider decides, one not classified yet.</td>
<td>The same stack by where each group parent is incorporated: 4 in the EU, 6 outside, 2 not stated.</td>
</tr>
</table>

Three rules hold on every screen:

- **Surface, don't judge.** Nothing is labelled sovereign or not. The lens is the reader's choice and
  is stated on screen. The default: *the operator's group parent is incorporated outside the EU*.
- **Every edge carries its evidence**: a file and line, or the source and date of an outside fact.
- **Unknown stays unknown.** What nobody knows is stored as an open question, never guessed. The tool
  says "nobody has looked", never "nothing is there". No alternative vendor is ever named.

## The graph is the memory

Three kinds of evidence sit in one Relate store and stay distinguishable:

| Layer | Source | Example |
|---|---|---|
| The code declares | A scan of imports, env names, deploy config | `app/payflows.py:7` reaches Payflows |
| An account observes | A read-only, dated read of Fly.io, Cloudflare DNS or Vercel | Cloudflare answers for 8 hostnames; requests pass through it on 1 |
| The owner states | A sentence, kept as a sentence with who said it and when | "There is no production stack for levelang." |

Beside the code graph, as nodes in the same store:

- **106 questions** (104 open, 2 closed): which region, which operator, who holds the shares.
  An answer's path lists the questions that lie on it.
- **Checked facts.** The agent found `ClickHouse Cloud | Remote, AWS eu-west-1` in a repository's own
  docs. Code checked the quote against the file, the question closed, and the "what if Amazon goes
  dark" answer for that repository changed.
- **What the documents say.** A line of a project's own prose about a dependency, checked against the
  file and shown beside the code's evidence. move-together's code names no database provider; its
  documents say "the same code runs against Supabase, a Postgres on AWS, or a local one", so Supabase
  stays a candidate, with that line beside it.
- **Searches that found nothing**, so the same dead end is not searched twice.
- **Coverage.** Per workspace, each hosted service is read, read in part, or not read. The unread ones
  are ranked by how much of your code rests on them: that list is where to connect next.

The committed store, `stack.rl`: 5,909 nodes, 18,488 relationships, 24 repositories in four workspaces
(15 real, 9 in two constructed examples), 33 organisations.

## Why a graph, and why Relate

"What breaks if Anthropic goes dark" is a path question that crosses repositories: a hook in a mobile
app, four imports, a call into another repository, that repository's model client, the API, the model,
the company. It is one Cypher query, it answers in under half a second, and every hop returns its
evidence. The memory is in the same store, so "which open questions lie on this path" is one more
pattern in the same query, not a join between two systems.

- **Embedded, one file.** `stack.rl` is committed. Clone the repository and every answer reproduces
  with no keys, no model and no server.
- **Rebuilt per move.** An agent's store is rebuilt from its journal on every move, in one to three
  seconds, which is what makes a run replayable.
- **Read-only over MCP.** The agent reads the graph through `relate serve --mcp`. No write tool is
  exposed, so it cannot change the graph except through the checked commands.

## Try it

Discovery needs the world: accounts, DNS, a model. The evidence does not. Every read the agent folds in
is a dated file in this repository, so what you can run depends only on what you bring. Each step
below adds one thing.

| You bring | You can run |
|---|---|
| Nothing | The [hosted version](#the-hosted-version): the page, and the graph in Cypher |
| A clone and [`uv`](https://docs.astral.sh/uv/) | The page, the questions, a recorded agent run replayed with no model, and its trail. No key, no network. |
| A model key | The agent itself, on a constructed stack whose account and DNS reads are committed: every kind of move, offline |
| Your own code | The agent on your repository, and public DNS reads of the hostnames it writes (network, no key) |
| Your own accounts | New reads of your Fly.io, Cloudflare and Vercel accounts, read-only, for the agent to follow |

```bash
git clone https://github.com/beverage/sovereign-stack && cd sovereign-stack && uv sync
```

**With a clone.** The page, What breaks and Where it runs as two views, served from the committed store
at `http://127.0.0.1:8765/` (or open `index.html` from disk: the same page, baked from `stack.rl`):

```bash
uv run python serve.py --store stack.rl
```

What breaks if one company goes dark, in the terminal, with the chain behind each answer:

```bash
uv run python queries.py --only what-if --org "Amazon"
```

A recorded agent run, rebuilt from its journal with no model, then how it came to know one thing. The
run started from a domain alone and used every kind of move: a DNS zone, two accounts, six repositories,
two public DNS reads ([the record](runs/praxanto-domain.md)):

```bash
uv run python -m lead replay runs/praxanto-domain.jsonl --store runs/replay.live
```

```bash
uv run python -m lead trail praxanto-reminders --store runs/replay.live
```

**With a model key: run the agent.** The agent is [Claude Code](https://claude.com/claude-code)
following one instruction file, [`agent/stack-scout/SKILL.md`](agent/stack-scout/SKILL.md). The
provider is Anthropic; it was built with Claude Opus 5.5 (`claude-opus-5-5`). The key goes where
Claude Code looks for it: sign in when it starts, or set `ANTHROPIC_API_KEY` in the shell you start it
from. Nothing in this repository reads the key. Open this folder in Claude Code and paste:

> Follow agent/stack-scout/SKILL.md. The lead is the domain praxanto.example. Your budget is twelve
> moves. Leads only: leave the questions open. Build the store in runs/mine.live with the journal
> runs/mine.jsonl. Before each move, say which frontier entry you chose and why. When you stop, say
> where nobody has looked.

Then ask it: *How do you know about praxanto-reminders?* Praxanto is a constructed example, and so are
its three account reads (under [`fixtures/accounts/`](fixtures/accounts/), labelled as constructed in
every piece of evidence they produce). The two DNS reads are real. The agent makes no new read: it only
folds in saved files, so this runs offline apart from the model. More prompts:
[`agent/START.md`](agent/START.md).

**With your own code.** Clone a repository into `demo-repos/` (git ignores that folder) and name it as
the lead, in the prompt above or by hand. Every move is one command, so no model is needed:

```bash
uv run python -m lead start repo <your-repo> --store runs/mine.live --journal runs/mine.jsonl
```

```bash
uv run python -m lead follow repo:<your-repo> --store runs/mine.live
```

`lead frontier --store runs/mine.live` lists what is left to follow. To read where a hostname your code
writes answers, ask public DNS (network, no key). The read is saved under `resolve/reads/`, and the
frontier then offers it:

```bash
uv run python -m resolve <hostname> --no-sync
```

**With your own accounts.** Each reader is read-only, keeps setting names but never values, and saves
its read under `account/snapshots/`, where `lead` finds it. Fly.io uses the login the `fly` command
holds, Vercel the login the `vercel` command holds, and Cloudflare a token in `CLOUDFLARE_API_TOKEN`:

```bash
uv run python -m account cloudflare <your-zone> --no-sync
```

Then start from your domain: `uv run python -m lead start host <your-zone> --store runs/mine.live --journal runs/mine.jsonl`.
These reads are of real accounts, so they stay on your machine: do not commit them.

## The hosted version

The same store, served read-only to anyone, with no password and no key, at
**https://sovereign-stack.fly.dev**.

- **The page:** [sovereign-stack.fly.dev](https://sovereign-stack.fly.dev/), with its two views,
  What breaks and Where it runs, drawn from the committed `stack.rl`. The old addresses `/blast.html`
  and `/map.html` lead to the view each was.
- **The graph itself, in Cypher,** over Neo4j's HTTP Query API. Relate serves it; the database is
  called `neo4j`. Every write is refused.

```bash
curl -s https://sovereign-stack.fly.dev/db/neo4j/query/v2 -H 'Content-Type: application/json' \
  -d '{"statement": "MATCH (s:Service)-[:OPERATED_BY]->(o:Org {name: $org}) RETURN s.name", "parameters": {"org": "Amazon"}}'
```

From any web page, the same request with `fetch` works: cross-origin requests are allowed. A Query API
client that asks for the discovery document at `/` with `Accept: application/json` gets Relate's.
The labels, relationships and properties are in [`docs/REFERENCE.md`](docs/REFERENCE.md#the-graph).

A statement runs for at most 10 seconds and may hold 192 MB of working memory. One that needs more is
stopped with an error, and the query service starts again within a few seconds; the pages are served
apart from it and stay up.

**A copy goes to Neo4j Aura** for browsing in Neo4j's own tools: every node but packages, and the files
that reach a service or another repository (886 nodes). Relate stays the store; the copy is pushed by
[`hosted/aura_copy.py`](hosted/aura_copy.py) after a change. The copy there now is the store of
9 December, the same one the hosted version serves.

**How it is built.** One container ([`Dockerfile`](Dockerfile), [`fly.toml`](fly.toml)) on one Fly.io
machine in Paris, behind Fly's TLS. [`hosted/start.sh`](hosted/start.sh) runs `relate serve --http`
on the store loaded into memory, which makes it read-only, and `serve.py` for the pages, which also
passes the Query API through so both share one address. The store is in the image, not on a volume:
an image built from a commit serves that commit's `stack.rl` with that commit's pages and queries, and
nothing on the machine can drift from the repository or be lost when it stops. A volume earns its place
only when something written there must outlive the machine, which a read-only store never does. The
same container runs locally:

```bash
docker build -t sovereign-stack . && docker run --rm -p 8080:8080 sovereign-stack
```

Agent runs in the browser, on the visitor's own key, are designed, not built: [`docs/LIVE-RUNS.md`](docs/LIVE-RUNS.md).

## More

| | |
|---|---|
| [`docs/REFERENCE.md`](docs/REFERENCE.md) | The command line: every query, the graph's schema, the memory commands, how to rebuild the store |
| [`lead/README.md`](lead/README.md) | Leads, the frontier and the moves |
| [`agent/stack-scout/SKILL.md`](agent/stack-scout/SKILL.md) | The agent's instructions |
| [`runs/`](runs/) | Two recorded runs: journal, log and write-up for each |
| [`DEMO.md`](DEMO.md) | The three-minute run-through |
| [`fixtures/`](fixtures/) | The two constructed examples, Praxanto and Flanova, and how they were written |

## Limits

- The agent's reach is what is on disk and what was read today. Fetching and checking a web page is
  the next piece.
- Three account connectors are built (Fly.io, Cloudflare DNS, Vercel). GitHub, Supabase, Grafana Cloud
  and Aiven are planned; the coverage view lists them as "not read".
- A region is recorded only when the code or its config writes one down.
- Ownership facts come from a seed table of dated sources, read by hand for this project.
