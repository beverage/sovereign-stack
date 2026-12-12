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

## Try it in five minutes

Two commands in a terminal, then everything is on the page. You need [`uv`](https://docs.astral.sh/uv/)
and, for the agent and Ask, one API key: Mistral's, Anthropic's or OpenAI's. Without a key the same path
works, with you choosing each move.

Most of the path happens in one place: the chat box at the bottom right of the page. You type **run**
there to start the agent, then ask it questions, and an answer can move the page to show you.

```bash
git clone https://github.com/beverage/sovereign-stack && cd sovereign-stack && uv sync
```

```bash
uv run python serve.py --store stack.rl --data
```

Then open `http://127.0.0.1:8765/me`.

1. Under **Praxanto, from its connectors**, choose **New workspace**. Paste your key in the field,
   then choose **Start the workspace**. Your browser keeps the key for that tab only. The server on
   your machine tells whose key it is from how it starts, sends it to that provider and nowhere else,
   and never writes it down. The chat box appears once there is a key. To add one later, paste it in
   the workspace's side panel, under Next moves.

   A key can also come from the shell that starts the server, and then the field stays empty:
   `MISTRAL_API_KEY`, `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`. Mistral's is used if several are set.

   | Your key | It is sent to | The model it runs | Runs of the agent, on 11 December |
   |---|---|---|---|
   | Mistral | `api.mistral.ai` | `mistral-medium-latest` | 12 moves in 14 to 45 seconds |
   | Anthropic (it starts `sk-ant-`) | `api.anthropic.com` | `claude-sonnet-5-5` | 12 moves in 19 to 20 seconds |
   | OpenAI (it starts `sk-`) | `api.openai.com` | `gpt-6.2-sol`, on OpenAI's priority tier | 12 moves in 17 to 21 seconds |

   The priority tier is faster, and OpenAI bills it at a higher rate: the same run took 27 seconds on
   the standard tier. `OPENAI_TIER=default`, in the shell that starts the server, asks for the standard
   one; so does the server, by itself, for an account that has no priority tier.
2. In the side panel, **Connect** each of the five. Each one asks its provider who the token is, as a
   real connector would, shows the account it connected as, and adds a place to start.
3. Type **run** in the chat box at the bottom right. The agent chooses up to 12 moves; each one appears
   in the conversation as a card with the model's reason, and both views grow as it goes. Each of the
   three models in the table reached all six repositories (211 nodes to between 320 and 328).
4. Stay in the chat and ask **What if Amazon goes dark?** The answer names the four projects that reach
   Amazon and the route each one takes (Amazon Bedrock, Payflows, Supabase, Matomo Cloud), and the page
   switches to What breaks with Amazon chosen. Then ask a few more, in any order:

   - **Why does praxanto-billing reach Amazon?** names the chain, Payflows then Amazon Cognito, and
     narrows What breaks to that one project.
   - **Who controls Supabase?** names the company that operates it and where it is incorporated.
   - **What don't we know yet?** counts the open questions by kind: where nobody has looked.

   Ask only reads. Code looks each fact up in the graph, and the model may give a number only as code
   returned it.
5. Choose **Activity**, at the top: every step so far, newest first, with who took it (you, or the
   agent and its model) and, under **Evidence**, why and on what. Then choose **Export**. The zip holds
   the workspace's journal, its Relate store in one `.rl` file, and `graph.cypher`, with a README.
6. In the same tab, open `http://127.0.0.1:8765/`. (A pasted key lives in that tab only, and without a
   key the main page shows no chat.) The same chat is there, on the committed store: 24
   repositories, 15 of them real. Ask **What if every US company cut us off?** The answer counts the
   projects that reach one, and the page switches to Where it runs under Controlled by.

![The chat open at the bottom right of What breaks, with questions to start from](docs/img/gallery-what-breaks.png)

*The chat on the main page. It offers questions to start from, and the line above the box says what a
question will be asked about.*

**Without a key.** Leave the field empty in step 1. In place of step 3, choose **Follow** on each entry
under **Next moves**: thirteen moves reach all six repositories (330 nodes). Steps 4 and 6 need the key;
the rest is the same.

**What is simulated.** Praxanto is a constructed example: a booking platform for clinics. Its GitHub,
Cloudflare and AWS are simulated. This server answers for them the way the real ones do, and the readers
reach them over HTTP as they would the real providers. Its Fly.io and Vercel are saved reads. No such
company, account, zone or repository exists. The store the server opens on, `stack.rl`, also holds 15
real repositories.

We run this path from a fresh clone before each release. Two optional checks in a terminal, a Cypher
query on the store and the export loaded into Neo4j, are under
[Why a graph, and why Relate](#why-a-graph-and-why-relate). Other ways in, such as your own code or your
own accounts, are under [More ways to try it](#more-ways-to-try-it).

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
agent reads what is on disk and the saved reads. Started from a lead of your own, it can also download
a public GitHub repository and make a public DNS read, each saved in the run's folder. Nothing it
downloads is run. It reads an account only through a connector you attach, read-only, and it reads no
web page yet.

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

- **108 questions** (106 open, 2 closed): which region, which operator, who holds the shares.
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

The committed store, `stack.rl`: 5,988 nodes, 18,615 relationships, 24 repositories in four workspaces
(15 real, 9 in two constructed examples), 53 organisations.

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

### Two optional checks, in a terminal

**The path, as one pattern.** A file uses a service. That service may rest on up to three more: one it
routes requests to, one whose model it serves, one it is hosted on. The last is operated by an
organisation, and that organisation is Amazon or was acquired by it. Asked of the constructed Praxanto
example in the committed store:

```cypher
MATCH p = (f:File)-[:USES]->(:Service)
          -[:ROUTES_TO|SERVES|HOSTED_ON]->{0,3}(:Service)
          -[:OPERATED_BY]->(:Org)
          -[:ACQUIRED_BY]->{0,3}(:Org {name: 'Amazon'})
WHERE f.repo STARTS WITH 'praxanto' AND NOT f.test
RETURN f.repo AS repo, [n IN nodes(p)[1..] | n.name] AS chain, count(DISTINCT f) AS files
ORDER BY repo, size(chain)
```

```
+----------------------+---------------------------------------------------+-------+
| repo                 | chain                                             | files |
+----------------------+---------------------------------------------------+-------+
| "praxanto-assistant" | ["Amazon Bedrock", "Amazon"]                      | 1     |
| "praxanto-assistant" | ["Qovery AI gateway", "Amazon Bedrock", "Amazon"] | 1     |
| "praxanto-billing"   | ["Payflows", "Amazon Cognito", "Amazon"]          | 1     |
| "praxanto-booking"   | ["Supabase", "AWS", "Amazon"]                     | 1     |
| "praxanto-web"       | ["Matomo Cloud", "AWS", "Amazon"]                 | 2     |
+----------------------+---------------------------------------------------+-------+
```

This is a shortened form of the query behind What breaks (`WHAT_IF` in [`queries.py`](queries.py)),
which also dates each acquisition and returns the evidence. `uv sync` installs the `relate` command, so
it runs from the clone, beside a running server:

```bash
uv run relate -d stack.rl --read-only "MATCH p = (f:File)-[:USES]->(:Service)-[:ROUTES_TO|SERVES|HOSTED_ON]->{0,3}(:Service)-[:OPERATED_BY]->(:Org)-[:ACQUIRED_BY]->{0,3}(:Org {name: 'Amazon'}) WHERE f.repo STARTS WITH 'praxanto' AND NOT f.test RETURN f.repo AS repo, [n IN nodes(p)[1..] | n.name] AS chain, count(DISTINCT f) AS files ORDER BY repo, size(chain)"
```

**The export, in Neo4j.** Load the `graph.cypher` from the zip of the five-minute path into an empty
Neo4j or Aura database: `cypher-shell -f graph.cypher`, or paste it into Neo4j Browser. It holds the
same nodes as the copy to Aura below: every node but packages, and a file only when it reaches a service
or another repository (314 of the 328 in the run timed in that path). Checked on Neo4j 5.26.

## More ways to try it

Discovery needs the world: accounts, DNS, a model. The evidence does not. Every read a move folds in
is a dated file in this repository. So the constructed example grows on your machine with no network,
and the one key anything here asks for is a model's key (Mistral's, Anthropic's or OpenAI's), for the
agent and Ask.

| You bring | You can run |
|---|---|
| A clone and [`uv`](https://docs.astral.sh/uv/) | The page and its three views. A graph of your own, grown from the constructed example one click at a time, and exported. The recorded run, replayed. The questions in the terminal. No key, no network. |
| A Mistral, Anthropic or OpenAI key | The agent choosing the moves, and Ask, which answers questions about what is on screen. Only the calls to that provider leave your machine. In the terminal, the agent runs on a Mistral key. |
| A network connection | A public GitHub owner or repository, or a domain of your own, as the lead. Repositories are downloaded from GitHub, and names are read from public DNS, as you follow them. No key. |
| Your own accounts | New read-only reads of your Fly.io, Cloudflare and Vercel accounts, for the moves to follow |

Everything below starts from the clone and the server of
[the five-minute path](#try-it-in-five-minutes).

**The key, in the shell.** The field on the page takes a Mistral, Anthropic or OpenAI key
([which model each runs](#try-it-in-five-minutes)). A Mistral key can also go in `MISTRAL_API_KEY`, in
the shell that starts the server; then the agent and Ask use Mistral's chat completions API, with
`mistral-medium-latest` unless you name another. To keep it off the screen and out of your shell's
history, run this, paste the key and press Enter:

```bash
read -s MISTRAL_API_KEY && export MISTRAL_API_KEY
```

With no Mistral key set, a server on your own machine takes `ANTHROPIC_API_KEY` or, after it,
`OPENAI_API_KEY` from the same shell, and runs the model a pasted key of that kind runs. It passes over
`ANTHROPIC_API_KEY` when `ANTHROPIC_BASE_URL` is also set, since that key is for another address.

The hosted copy runs `mistral-large-latest`, which gives fuller answers; to do the same, also run
`export MISTRAL_MODEL=mistral-large-latest`. `CLAUDE_MODEL` and `OPENAI_MODEL`, set the same way, name
another model for a pasted Anthropic or OpenAI key. An OpenAI key is used on OpenAI's Responses API,
with the model's reasoning at `low`; `OPENAI_REASONING` names another level. `gpt-6-luna` and `gpt-5.4`
take `none`: on 11 December they made the same run in 14 to 21 seconds, and `gpt-6-luna` reached five
of the six repositories in one run of three. With no key, everything below still works except the
agent and Ask.

**The page.** `http://127.0.0.1:8765/` shows the committed store in three views: What breaks, Where it runs, and
Graph, every node and relationship drawn as a network (the same nodes as `graph.cypher`; click one for
its properties). **Export**, at the top, downloads the store and `graph.cypher`. (`index.html`, opened
from disk, is the same page, baked from `stack.rl`, without the Graph view.) **Build your own**, at the
top right, leads to `http://127.0.0.1:8765/me`, where you grow a graph of your own. Each one is kept
in a folder under `investigations/`, which git ignores.

**The box at the bottom right.** In a workspace it takes four orders, besides questions: **run**,
**keep going**, **stop** and **follow X**, where X names an entry of the panel's next moves. Ask itself
never makes a move: it reads the graph, and changes only what the page shows.

**Grow a graph, with no key.** On `/me`, choose **Start from praxanto.example**. Praxanto is a
constructed example: a booking platform for clinics, with six repositories and accounts on Cloudflare,
Vercel and Fly.io. No such company or account exists. The investigation opens on the views, with
a side panel:

- **Next moves** lists what code can follow next, each with why and the evidence for it.
- **Follow** makes that one move, with its checks, and redraws both views.

Eleven moves reach all six repositories and the 18 services behind them, through a DNS zone, two
accounts and two public DNS reads. Every move reads files in this repository:

- the six repositories under [`fixtures/reference-stack/`](fixtures/reference-stack/);
- three account reads under [`fixtures/accounts/`](fixtures/accounts/), which are constructed and
  labelled so in every piece of evidence they produce;
- two real public DNS reads, saved on 9 December 2026 under [`resolve/reads/`](resolve/reads/).

The second example, Flanova, stops after one move. Its web app calls its API at a Scaleway address,
and no move follows Scaleway yet.

**With a key: let the agent choose.** With a key pasted on the page, or a Mistral key set as above,
start Praxanto on `/me` from its domain, then choose **Let the agent choose**, or type **run**.
`--agent-model <name>` on `serve.py` picks another Mistral model.

- **Each turn,** the model is shown the frontier and picks one entry, with a one-sentence reason. Code
  makes the move and its checks, as it does for Follow.
- **The budget** is 12 moves at most.
- **The agent's choices** lists each move while it runs; **Activity**, at the top, keeps each one with
  its reason and the tokens that turn used, and when the run started and stopped. **Stop the agent** stops it.
- **The model has four tools and no shell:** the frontier, follow one entry, the trail to a name, and
  read-only Cypher on the graph.
- **What reaches the model's provider** (Mistral, Anthropic or OpenAI, whichever the key is from) is
  the frontier, evidence quoted from the files, and the graph's own answers. The key is sent to that
  provider only, and is never written down.

The same loop runs in the terminal, on a store of its own:

```bash
uv run python -m lead start host praxanto.example --store runs/mine.live --journal runs/mine.jsonl
```

```bash
uv run python -m lead auto --store runs/mine.live
```

It prints each move with the model's reason, then why it stopped and how far the graph grew. Then
ask how it came to know one thing:

```bash
uv run python -m lead trail praxanto-reminders --store runs/mine.live
```

**Without a key, the same loop.** A stand-in can take the model's place: `--agent-stand-in
runs/praxanto-domain.jsonl` on `serve.py`, or `--stand-in runs/praxanto-domain.jsonl` on `lead auto`.
It makes the recorded run's moves in order, and wherever its name is shown it says it is not a model.

**The recorded run.** [`runs/praxanto-domain.md`](runs/praxanto-domain.md) records a run from the same
domain. Claude Code was the agent, following [`agent/stack-scout/SKILL.md`](agent/stack-scout/SKILL.md);
that way needs an Anthropic key, and [`agent/START.md`](agent/START.md) has its prompts. The run's
journal rebuilds the same store with no model:

```bash
uv run python -m lead replay runs/praxanto-domain.jsonl --store runs/replay.live
```

What breaks if one company goes dark, in the terminal, with the chain behind each answer:

```bash
uv run python queries.py --only what-if --org "Amazon"
```

**With a network connection: a lead of your own.** On `/me`, under **Start from a lead of your own**,
name a public GitHub owner or repository, or a domain.

- An owner's public repositories go on the frontier. Following one downloads it from GitHub and scans
  it. Nothing in it is installed, built or run.
- A domain's names are read from public DNS as you follow them. Each read is saved in the
  investigation's folder.
- These are the only moves that reach GitHub or DNS.
- Without a token, GitHub allows 60 API calls an hour. `GITHUB_TOKEN`, in the server's shell, lifts
  that.

**With your own code.** Clone a repository into `demo-repos/` (git ignores that folder) and name it as
the lead. Every move is one command, so no model is needed:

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

**With your own accounts.** Each reader is read-only. It keeps setting names but never their values,
and saves its read under `account/snapshots/`, where `lead` finds it. The readers sign in like this:

- Fly.io: the login the `fly` command holds;
- Vercel: the login the `vercel` command holds;
- Cloudflare: a token in `CLOUDFLARE_API_TOKEN`.

```bash
uv run python -m account cloudflare <your-zone> --no-sync
```

Then start from your domain: `uv run python -m lead start host <your-zone> --store runs/mine.live --journal runs/mine.jsonl`.
These reads are of real accounts, so they stay on your machine: do not commit them.

## The hosted version

A copy of ours runs at **https://sovereign-stack.fly.dev**, behind one shared key: it is for us, not a
public demo. To try it yourself, run it on your own machine
([Try it in five minutes](#try-it-in-five-minutes)).

- **The page,** with its three views and Ask, drawn from the committed `stack.rl`, and Export.
- **Workspaces:** investigations, the simulated providers' among them (Praxanto's GitHub, Cloudflare and
  AWS: constructed, no such company exists). Everyone with the key shares them. They are kept on a volume.
- **The graph itself, in Cypher,** over Neo4j's HTTP Query API at `/db/neo4j/query/v2`, from a browser
  that has given the key. Relate serves it; every write is refused.

A statement runs for at most 10 seconds and may hold 192 MB of working memory. One that needs more is
stopped with an error, and the query service starts again within a few seconds; the pages stay up.

**A copy goes to Neo4j Aura** for browsing in Neo4j's own tools: every node but packages, and the files
that reach a service or another repository (886 nodes). Relate stays the store; the copy is pushed by
[`hosted/aura_copy.py`](hosted/aura_copy.py) after a change. The copy there now is the store of
9 December.

**How it is built.** One container ([`Dockerfile`](Dockerfile), [`fly.toml`](fly.toml)) on one Fly.io
machine in Paris, behind Fly's TLS. [`hosted/start.sh`](hosted/start.sh) runs `relate serve --http`
on the store loaded into memory, which makes it read-only, and `serve.py` for the pages, which also
passes the Query API through so both share one address. The committed store is in the image, so an
image built from a commit serves that commit's `stack.rl`; the workspaces are on a volume
(`stack_data`, at `/data`), so they outlive a deploy. Its Fly secrets: `SITE_KEY` (the shared key; a
wrong one is answered after a second, one at a time for the whole site) and `MISTRAL_API_KEY`.

## More

| | |
|---|---|
| [`docs/REFERENCE.md`](docs/REFERENCE.md) | The command line: every query, the graph's schema, the memory commands, how to rebuild the store |
| [`lead/README.md`](lead/README.md) | Leads, the frontier and the moves |
| [`lead/agent.py`](lead/agent.py) | The agent: its loop, its four tools and its budget, and the three providers a key can be from |
| [`agent/stack-scout/SKILL.md`](agent/stack-scout/SKILL.md) | The instructions Claude Code followed in the recorded runs |
| [`runs/`](runs/) | Three recorded runs: journal, log and write-up for each |
| [`DEMO.md`](DEMO.md) | The three-minute run-through |
| [`fixtures/`](fixtures/) | The two constructed examples, Praxanto and Flanova, and how they were written |

## Limits

- The agent's reach is what is on disk and the saved reads, plus, from a lead of your own, public
  GitHub repositories and public DNS. Fetching and checking a web page is the next piece.
- Three account connectors are built (Fly.io, Cloudflare DNS, Vercel). GitHub, Supabase, Grafana Cloud
  and Aiven are planned; the coverage view lists them as "not read".
- A region is recorded only when the code or its config writes one down.
- Ownership facts come from a seed table of dated sources, read by hand for this project.
