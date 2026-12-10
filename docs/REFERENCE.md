# Reference: the command line, the graph and the memory

This is the longer, command-line account of the project. The front page is [`README.md`](../README.md);
the agent that grows a store from one lead is described in [`lead/README.md`](../lead/README.md) and
[`agent/START.md`](../agent/START.md).

**Figures in this file were written against an earlier store** (15 repositories, 5,703 nodes, 18,038
relationships, 80 questions). The committed store now holds 24 repositories in four workspaces, 5,988
nodes, 18,614 relationships and 108 questions; `uv run python queries.py` prints the current ones. The
commands and the design are unchanged. Run every command from the repository root.

Point it at a repository. It builds a graph of the code's packages, the services the code calls, and
who runs those services and where. An agent then answers one question from that graph:

**"If this provider became unavailable, what breaks, how deep does it go, and who controls it?"**

The graph is the agent's context and its memory. It holds what the scan found, what the agent has
since found (each fact with a quoted line that code has checked), what the agent searched for and did
not find, and what nobody knows yet, stored as open questions.

Everything runs on [Relate](https://relatedb.ai), embedded. The store is committed
(`stack.rl`), so every answer below can be reproduced from a clone with no keys, no model and no
network beyond installing one Python package.

Built for the AI Tinkerers × Neo4j Builders Day (Paris, 8 December 2026) and the Relate global
hackathon.

## What it answers

```
$ uv run python queries.py --only what-if --org "Amazon" --repo move-together

=== 2. What if Amazon went dark (in move-together): features that reach it, and the chain that explains why ===
    (ownership as of 2026-12-08; fallbacks are not subtracted yet; a documented local alternative is flagged)

  move-together / apps/web: Qovery AI gateway -> Amazon Bedrock -> Amazon
      1 files (medium confidence)
      e.g. apps/web/src/server/model.ts:31  (env HACKATHON_AI_KEY)  because  .env.example:8: The model: Claude on
      Amazon Bedrock through the hackathon gateway, under the names the Qovery challenge uses.
  move-together / db: Supabase -> AWS -> Amazon
      2 files (medium confidence); 2 of them have a local alternative documented
      e.g. db/cli.ts:11  (env DATABASE_URL)  because  .env.example:3: Postgres, pooled connection string (Supabase: …)
  …
  Distinct files (a file on two chains is counted once): move-together 6

  Not evidenced, on this answer's path (open questions; `python -m memory show <id>`):
      q38: Where does Qovery AI gateway run for move-together? No region is written in the code or config the scan reads.
      q76: Which AWS region runs the Bedrock models behind the Qovery AI gateway? Nothing read so far states it.
  …
  Behind those files, following imports (a file that imports one of them, and so on):
      move-together: 68 more files, by imports away: 68 at 1
```

(Shortened; the command prints five chains.) The first chain is the point. The code calls a gateway
run by a Paris company. Nothing in the import list says Amazon. The hop to Bedrock comes from a comment
in the repository's own `.env.example`, and the graph carries that line as the evidence.

A second case, where nothing is hidden and the answer still depends on which question you ask.
`edth-hackathon` calls only European providers by default (Mistral, and Overpass for map data), has a
fully offline mode, and pins its host to Paris. The same host is a Delaware company:

```
$ uv run python queries.py --only what-if --org "Vercel" --repo edth-hackathon
  no file in the scanned code calls it

  Deployed on it (a deploy config in the repository; whether that deployment is live today is not in the code):
      edth-hackathon: Vercel -> Vercel (regions: cdg1); evidence vercel.json
```

On the map this is one pin that changes with the lens: blue in Paris under "Runs in", an orange line
to San Francisco under "Controlled by". The team had written the same thing down themselves
(`docs/overview.md:25`: "Vercel itself is a US company; we accept that for now"). The tool reaches
it from one config file, and leaves the judgement where it was.

Three rules hold everywhere:

- **Surface, don't judge.** Nothing is labelled sovereign or not. "Exposed" is a lens the reader
  chooses. The default lens, stated on screen every time, is *the operator's group parent is
  incorporated outside the EU*.
- **Every edge carries its evidence**: a file and line, or the source and date of an outside fact.
  Unknown stays `unknown`, and an unknown is recorded as a question, not guessed.
- **No alternatives are named.** What a client needs from a replacement is the client's business.

## What is in the store

`stack.rl` holds 15 repositories: seven hackathon projects (eight repos, 26 September to 5 December
2026) and one product, levelang, which is seven repos that call each other.

| | |
|---|---|
| Nodes | 5,703: 3,297 packages, 2,078 files, 41 services, 27 organisations, 64 assets, 32 features, 15 repos, 14 regions, 20 places, 80 questions, 1 fact, 6 recorded searches, 3 workspaces, and from the accounts read: 4 accounts, 10 deployments, 2 zones, 9 hostnames |
| Relationships | 18,038: 7,989 `DEPENDS_ON`, 6,201 `IMPORTS`, 832 `USES`, 15 `CALLS` between repos, 5 hidden hops between services, 1 dated acquisition, 8 `FRONTED_BY` from the DNS read |
| Size and build time | 6.7 MB, about 6 seconds for all 15 |

The outside facts (who operates a service, where that company is incorporated, which company an EU
customer contracts with) are in `seed/providers.toml`, one row per group parent, each with its source
and the date it was read.

## How Relate is used, and why

A question like "what breaks if Anthropic goes dark" is a path question, and the paths cross
repositories. This is one of them, as `queries.py --only what-if --org "Anthropic"` prints it:

```
  The longest chain, end to end:
      levelang-app/hooks/useSettingsData.ts  imports
      levelang-app/hooks/useTranslationModels.ts  imports
      levelang-app/services/api/index.ts  imports
      levelang-app/services/api/http-client.ts  imports
      levelang-app/constants/EnvConfig.ts  calls the app levelang-backend-staging  (constants/EnvConfig.ts:136)
      levelang-backend/src/clients/client_factory.py  reaches Anthropic API  (src/clients/client_factory.py:73, env ANTHROPIC_API_KEY)
      Anthropic API -> Claude models -> Anthropic
```

A hook in a mobile app, four imports, a call into another repository, that repository's model client,
the API, the model, the company. It is one Cypher query: a shortest path over `IMPORTS`, a `CALLS`
edge, and a quantified path over the provider hops. The whole what-if answer takes under half a
second, and every hop returns its evidence. The same store holds the agent's memory as nodes beside
the code graph, so "which open questions lie on this answer's path" is one more pattern in the same
query language, not a join between two systems.

Relate is used in five ways:

| Mode | Where | Why this mode |
|---|---|---|
| **Embedded, single `.rl` file** | `stack.rl`, opened in-process by `scan`, `queries.py`, `pages.py` and `memory` through `relate.connect()` | The whole graph is one committed file a judge can inspect. No server, no keys. |
| **Embedded, directory store, followed live** | `stack.live/` (git-ignored), served by `relate serve --read-only=live` | An agent session needs a reader that stays open while a writer commits. A `.rl` file cannot be served live; a directory store can. A fact the agent records is in its next read. |
| **MCP, read-only** | `agent/relate-mcp.sh`, wired in `.mcp.json` | The agent reads the graph with `read_cypher` and `get_schema`. Read-only mode exposes no write tool, so the agent cannot write Cypher at all. |
| **HTTP Query API, read-only, hosted** | `hosted/start.sh`: `relate serve --http` on `:memory:`, loaded from `stack.rl`, behind Fly's TLS (README, "The hosted version") | Anyone can query the graph with Neo4j's Query API and no password. A store loaded into memory from a `.rl` file refuses every write, so being open costs nothing. |
| **Push to Neo4j Aura** | `hosted/aura_copy.py`: `relate push` with a scope query and relationship keys | A copy to browse and share in Neo4j's own tools. Relate stays the store; nothing is read back from Aura. |

Relate features the code relies on: `MERGE` in `UNWIND` batches for loading, uniqueness constraints
on every label, quantified path patterns with an inline relationship filter
(`-[q:ACQUIRED_BY WHERE q.date <= $as_of]->{0,3}`) for dated ownership, `EXISTS { }` subqueries, and
shortest paths over `IMPORTS`.

One writer at a time is Relate's rule, and the design follows it: the scan writes, the `memory`
command takes the writer briefly for each checked fact, and everything else opens the store read-only.

## Run it

You need [`uv`](https://docs.astral.sh/uv/). It installs Python 3.12 and the one dependency,
`relate-db`.

```bash
git clone https://github.com/beverage/sovereign-stack && cd sovereign-stack
```

```bash
uv sync
```

Then, against the committed store:

```bash
uv run python queries.py
```

That prints query 1 (exposure under the lens), query 2 (what if Amazon went dark) and query 3 (what
the memory holds). More:

```bash
uv run python queries.py --only what-if --org "Anthropic"
```

```bash
uv run python queries.py --only what-if --org "ClickHouse, Inc." --repo mistral-hackathon --as-of 2025-12-31
```

```bash
uv run python queries.py --only memory
```

```bash
uv run python -m memory questions --kind open
```

```bash
uv run python -m memory show q30
```

```bash
uv run python pages.py
```

- `--as-of` asks the question of another date. Langfuse was a Berlin company until ClickHouse, Inc.
  acquired it on 16 January 2026. As of 2025-12-31 the query above lists 5 files; today it lists 12,
  because Langfuse's 7 now count under ClickHouse.
- `--only memory` shows what the agent has found and the reuse count: 58 provider needs across 15
  repositories were met by 30 lookups, because a provider's facts are looked up once and serve every
  repository that reaches it.
- `pages.py` writes `index.html`, one page with two views. **What breaks** (its data from `blast.py`) is
  the what-if answer drawn as a graph: pick an organisation and see the
  repositories, features and provider chains that reach it, with the files behind them through imports,
  the repositories that call in from outside, and a "?" wherever the graph holds an open question. A
  band is as thick as the number of distinct files on it; pointing at any bar or band shows the evidence
  line behind it. What an account read found in front of a repository is drawn apart, as a double line
  through each hostname (solid where requests pass through the provider, broken where it answers the name
  only), with the date of the read, and is counted in hostnames, never in files. The numbers are the same
  queries `queries.py` runs.
- **Where it runs** (its data from `map.py`) shows where each dependency runs, who you sign with and
  who controls it. A dependency with no region written in the code is listed, never placed by guess.
  The shelf it sits on is split by who decides where it runs (`region_set` in `seed/providers.toml`):
  the customer picks a region per project, so a config, an account read or the host name could say
  which; the provider decides for every customer, so one fact from the provider would settle it
  everywhere; or it is off the request path (builds, signing, distribution). The classification is ours,
  from general knowledge of each product, with no source recorded yet, and the page says so. The what-if
  answer prints the same line under each open region question.
  What public DNS showed for a hostname a project writes (see "A third source: public DNS") is shown
  under that project in the detail, in the table, and as a line under the shelf split naming the services
  DNS answered in a cloud region for (Grafana Cloud and Payflows today). It places nothing: such a
  service stays on the shelf. Where the code writes a region too, the detail says whether DNS agrees
  (payflows-hackathon's Cognito host does). The what-if prints the same reads under each open region question.
  A region is tied to its route. The region written for a service is for the route where the code calls
  it itself; when the same project also reaches that service behind another one (move-together's Bedrock,
  `eu-west-3` for the direct route, also reached behind the Qovery AI gateway), the pin says "direct route
  only" and the other route's region stays unwritten. A hop read from the very line the region was read
  from (payflows-hackathon's Cognito host) is the same route, and is not flagged.
  Country outlines come from `seed/world-110m.json` (`countries-110m.json` from the `world-atlas`
  package, Natural Earth data). Natural Earth draws Crimea under Russia; `map.py` redraws it as part of
  Ukraine, the border the UN General Assembly recognises (resolution 68/262).

To inspect the store directly, install the Relate CLI (`curl -sSfL https://relatedb.ai/install.sh | bash`):

```bash
relate info --database ./stack.rl
```

```bash
relate query "MATCH (q:Question {status: 'open'}) RETURN q.id, q.kind, q.text LIMIT 10" --database ./stack.rl --read-only --mode table
```

## The agent

The agent is Claude Code with one prompt file and one MCP server. Both are in this repository.

- **The prompt:** [`.claude/skills/sovereignty-analyst/SKILL.md`](../.claude/skills/sovereignty-analyst/SKILL.md).
  It sets what the agent may say (the three rules above), gives it the graph's schema, and tells it
  how to work the open questions.
- **The graph, over MCP:** `.mcp.json` starts `agent/relate-mcp.sh`, which runs
  `relate serve --mcp stdio` read-only. It needs the Relate CLI. With no `stack.live` it serves a copy
  of `stack.rl` from memory.

Open the folder in Claude Code, allow the `relate` server when asked, and ask:

> What breaks in move-together if Amazon goes dark?

> Work the open questions for 404-brainnotfound.

The second needs the scanned repositories on disk (see "Rebuild it"), because the agent reads them to
find evidence. The first works from a bare clone. Any other MCP client can use the same server:
`sh agent/relate-mcp.sh`.

### What the agent can and cannot do

It reads the graph through MCP, and it reads files under `demo-repos/` as data. It never runs,
builds or installs anything from a scanned repository, and never opens a real `.env`.

Its only way to change the graph is `python -m memory`, and that command checks before it writes.
This is the form, and the first fact on record (it needs the scanned repository on disk, to
check the quote):

```bash
uv run python -m memory fact q30 --value cloud=aws --value code=eu-west-1 \
    --repo mistral-hackathon --file docs/where-things-are.md --line 16 \
    --quote "| ClickHouse Cloud | Remote, AWS \`eu-west-1\` |"
```

A fact is refused unless the quoted text is on that line of the scanned file, the value comes from the
seed table's vocabulary (a region code of a known cloud, a service already in the table), and the line
names the service. A made-up quote, a wrong line, a file from another repository, a vendored file and
a real `.env` are all refused. The model chooses where to look. It does not get to assert.

That fact is in the committed store, and it changes an answer. Before it, "what if Amazon goes dark"
for `mistral-hackathon` returned nothing. Now:

```
$ uv run python queries.py --only what-if --org "Amazon" --repo mistral-hackathon
  nothing in the scanned code reaches it

  Also running in a region of a cloud Amazon operates, by the repository's own account
  (the provider's chain does not say so; the repository does):
      mistral-hackathon: ClickHouse Cloud in eu-west-1 (Ireland), 11 files; docs/where-things-are.md:16:
      "| ClickHouse Cloud | Remote, AWS `eu-west-1` |"  [found by the agent, quote checked against the file]
```

## The memory

Three node types sit beside the code and provider graph:

```
(Question {id, kind, status, text})-[:ABOUT]->(Asset|Org|Repo|Service)   something not known
(Fact {value, quote, evidence, checked, as_of})-[:ANSWERS]->(Question)   an answer, with the line that proves it
(Look {places, note, on})-[:FOR]->(Question)                             a search that found nothing
(Fact {kind: 'document', quote, evidence, setting})-[:ABOUT]->(Repo)      what the project's own prose says,
(Fact {kind: 'document'})-[:NAMES]->(Service)                               answering no question
```

- **The scan opens the questions itself**, from what it knows it does not know: an asset with no
  region written down (45, one since closed), a connection setting with nobody evidenced behind it (22), an
  organisation whose sources do not state where it is incorporated (8). The seed table and the agent
  can open more (5). 80 are on record: 79 open, 1 closed.
- **A fruitless search is remembered** as a `Look`, so the next run starts somewhere else.
- **Facts are dated, and so is ownership.** An acquisition is an edge with a date, so the memory
  knows when "Langfuse is a Berlin company" stopped being the whole answer.
- **The project's own prose is read too.** A line of a repository's README, docs, decision records
  or comments that says something about a dependency, and answers no question, is recorded as what the
  documents say (`memory says`). It is checked as a fact is: the words must be on that line (a sentence
  may run across comment lines, quoted without the markers), they must name a provider the seed table
  knows and the repository uses, and a setting given with it must be written there. It changes no edge.
  The what-if, the map and the blast page quote it beside the code's evidence, as the documents'
  account. For move-together the code shows `DATABASE_URL` and an `.env.example` comment that names
  Supabase, so Supabase is a candidate; its documents add that "the same code runs against Supabase, a
  Postgres on AWS, or a local one" (`db/client.ts:1`) and "Supabase in Paris, or what the Qovery
  environment provides" (`scripts/bootstrap.mjs:82`). Supabase stays a candidate, now with the
  documents' own account of the alternatives beside it. Six such lines are on record, all from
  move-together; `uv run python -m memory said` lists them.
- **A region can be named by its place.** "Supabase in Paris" names no region code. It is accepted
  (`memory fact q39 --value place=Paris …`) because the seed table ties Supabase to AWS, and AWS has
  exactly one region in Paris, `eu-west-3`; where two of the service's clouds have a region in the same
  place, the line must name the code, or `cloud=` is given. The pin is drawn dashed, its detail says the
  code came from the place, and a pin every project reaches only through a candidate is labelled
  "a candidate".
- **It replays with no model.** Every write goes to `memory/journal.jsonl` first. A scan rebuilds the
  store from the code and replays the journal. A fact is checked when it is recorded; the replay
  applies it as recorded and does not read the file again.

## The graph

```
(Repo)-[:HAS]->(Feature)<-[:PART_OF]-(File)
(File)-[:IMPORTS]->(File|Package)        (Repo)-[:DECLARES]->(Package)-[:DEPENDS_ON]->(Package)
(File)-[:USES {via, evidence, basis, confidence, alt_local, mode, mode_basis}]->(Service)
(File)-[:CALLS {app, via, evidence}]->(Repo)             a file names an app another repository deploys
(Repo)-[:DEPLOYS_TO {evidence}]->(Service)
(Service)-[:ROUTES_TO|SERVES|HOSTED_ON {source, as_of}]->(Service)       hidden hops
(Service)-[:OPERATED_BY {role}]->(Org)-[:ACQUIRED_BY {date, source}]->(Org)
(Repo)-[:HAS_ASSET]->(Asset)-[:OF]->(Service)
(Asset)-[:IN {evidence, confidence}]->(Region)-[:AT]->(Place)
(Org)-[:OFFICE {role, entity}]->(Place)
(Account {org, read, by})-[:WITH]->(Service)             a provider account that has been read
(Account)-[:RUNS]->(Deployment {status, machines, started, commit, secret_names, env_names})
(Deployment)-[:RUNS_IN {machines, started, read, evidence}]->(Region)
(Asset)-[:OBSERVED_AS]->(Deployment)-[:BUILT_FROM {commit, evidence}]->(Repo)
(Resolution {name, read, by, status, chain, summary})-[:FOR]->(Service)     a public DNS read of a hostname
(Resolution)-[:FRONTED_BY {ranges, lists, read, evidence}]->(Org)           an anycast or CDN address: who fronts it
(Resolution)-[:ANSWERS_FROM {shows, ranges, read, evidence}]->(Org)        a cloud's regional range, or a registry's holder
(Resolution)-[:ANSWERS_IN {ranges, lists, read, evidence}]->(Region)       where the name answered, by DNS, on that date
(Resolution)-[:ALIAS_OF {name}]->(Service)                                  a name in its CNAME chain is that service's
(Asset)-[:RESOLVED_AS {host, files}]->(Resolution)                          the asset's repository writes that hostname
```

How a `USES` edge is decided (`scan/attribute.py`): a hostname written in code or an SDK import is the
strongest evidence. A comment attributes a setting only if it sits directly above it in the example
file, or is a README or compose line that names it. A vendor's word in a variable name never
attributes by itself. `DATABASE_URL` is Supabase in one of these repositories and Aiven in another,
and only the evidence says which.

**Candidates.** When only prose names the provider, and the setting's name names none
(`DATABASE_URL`, `HACKATHON_AI_BASE_URL`), the edge is kept but marked `candidate`, with the reason:
documented, not confirmed. The code shows a generic client (move-together talks plain Postgres, and
`db/client.ts:1` says the same code runs against Supabase, a Postgres on AWS or a local one); only the
documents say who is behind it. The mark goes when the code names the provider itself (its hostname or
its SDK, anywhere in the repository) or a default value points at it. A candidate still reaches the
provider, so it stays on every chain, and every answer counts it apart: in move-together, 10 files reach
Amazon and 5 of them only through a candidate (Supabase and the Qovery AI gateway). 15 settings in 10
repositories are candidates. On the pages, a candidate's band is dash-dot.

Every `USES` edge is marked `download` or `call`, from what its evidence shows. It is a download when
the address is a file to fetch: a path the seed table marks as a provider's file route (Hugging Face's
`/resolve/`), or one ending like a model, dataset or archive; or when the line that ties a setting to
the provider calls it a download. Everything else is a call. 6 of the 832 uses are downloads, all from
Hugging Face. The queries say so: under the lens, Hugging Face is reached by 6 files and called by none.

Test files, and benchmark or spike scripts, are flagged by path and left out of every count. Their
edges stay in the graph and the queries print them on a separate line.

## A second source: the account

The code says what a repository is set up to do. A provider account says what is running. `account/`
reads a Fly.io organisation through the `fly` command line and keeps what it shows beside what the
code declares, never in place of it:

```bash
uv run python -m account fly levelang-staging levelang-app
```

```bash
uv run python queries.py --only account
```

It runs read-only listings only (apps, machines, volumes, releases, certificates, and the names of
secrets and environment variables). A setting's value is never kept: the collector drops it before
anything is written. Each read is saved under `account/snapshots/` and replayed by every scan, so the
store rebuilds from a clone without access to the account. The constructed Praxanto example has three
reads of its own under `fixtures/accounts/`, labelled as constructed; no scan folds them in, only an agent
run that follows them (`runs/praxanto-domain.md`).

On the two organisations read on 8 December 2026 (8 apps), the comparison shows:

- **Where it runs.** `levelang-redis-staging` is declared in `cdg` (Paris) and has one machine there
  and one in `ams` (Amsterdam).
- **Whether it is live.** Each declared deployment gets a line: deployed or suspended, how many
  machines were started at the read, the date of the last release. Six apps that deploy configs
  declare are in neither organisation.
- **Which code is running.** Images built in GitHub Actions carry the repository and commit as labels.
  Three running apps were built from the commit the scan read; two were built from another.
- **What nobody declared.** One app runs in the account and no scanned repository has a config for it.
- **Which paths are configured.** The setting names the code reads on its way to a provider are set
  against the names the running apps have. `levelang-backend` reads `ANTHROPIC_API_KEY` and no app
  read has it set; the apps have `GRADIUM_API_KEY` set and the scan tied it to no provider there.

A DNS account is read the same way. With `CLOUDFLARE_API_TOKEN` set to a read-only token:

```bash
uv run python -m account cloudflare levelang.app afterflow.stream
```

It reads the DNS records of the zones named, and no others, and the Pages projects behind them. A
hostname is joined to an app when its record points at the app's address or the app holds a
certificate for the name, and so to the repository behind that app. The repository is then fronted by the DNS provider, which no file in its
code names: the what-if answer lists it under "In front of it", and says whether requests pass through
(proxied) or the provider only answers the name. Addresses and the text of TXT records are not kept.

What the owner says about a declared deployment is a third, weaker source, kept in
`account/stated.json` with who said it and when. Three production apps that `levelang-backend`'s
configs declare are in neither organisation, and the owner has stated there is no production stack;
the queries print that as a statement, not as something read from an account.

The match between an app and a repository is by app name (the name in the deploy config) and by the
image label; an app with neither stays unmatched and is listed as such.

## A third source: public DNS

An account read needs the account. Public DNS and the address ranges providers publish need nothing:
no key, no login. `resolve/` asks where a hostname answers and who holds the address it answers from:

```bash
uv run python -m resolve --held
```

```bash
uv run python -m resolve api.gradium.ai u.expo.dev
```

```bash
uv run python -m resolve
```

The first lists the hostnames the store holds (written in a scanned repository's code outside tests
and probes, or a name in a zone read) and which have a saved read; it reads nothing. The second reads
the names given. The third folds the saved reads into the store and reads nothing.

A read asks public DNS over HTTPS (`dns.google`, with no client subnet sent) for the name's A and AAAA
records and follows its CNAME chain. Each address is matched against the lists providers publish: AWS
`ip-ranges.json` (which gives the region), Google Cloud's `cloud.json` (by region) and Google's
`goog.json`, Cloudflare's and Fastly's lists, and Azure's service tags. An address in none of them is
looked up in the regional internet registry over RDAP, which says which organisation holds the block.
Each read is saved as one file under `resolve/reads/`, with its date, the address of every query and
the publication mark of every list, and every scan replays the saved reads, so the store rebuilds from
a clone with no network. A read keeps the names in the chain and the ranges the addresses fall in,
never an address, and never a registry's contacts: only the organisation it records as the holder.

What an address shows is read strictly:

- **An address in a regional range** (an AWS region, a Google Cloud region, an Azure region) shows
  where the name answered on that date, for that asker. It is recorded as DNS evidence with its date,
  on its own edge (`ANSWERS_IN`), never as the code's `IN`: no pin is drawn from it, and the region
  question stays open. The map and the what-if show it as DNS evidence, with its date.
- **An anycast or CDN address** (Cloudflare, CloudFront, Global Accelerator, Fastly, Google's own
  network, Azure Front Door) says who fronts the name, not where the service runs. `FRONTED_BY`, no
  region.
- **An address a registry records for an organisation** says whose address it is. No region: the
  registry's country is the holder's, not the machine's. Fly.io and Vercel publish no ranges, so
  their addresses are named this way, or by the CNAME.
- **A CNAME into a provider's domain** names the provider (`ALIAS_OF`), as the seed table's host
  patterns read it; a CDN's domain names the front.

A repository is tied to a read only through an asset whose own code writes that hostname for that
service (`RESOLVED_AS`). A service-level read, such as `api.anthropic.com` for a repository that
imports the SDK and never writes the name, stays on the service.

The 30 hostnames read on 8 December 2026:

| What the read shows | Hostnames |
|---|---|
| answers in a cloud region | `otlp-gateway-prod-eu-west-2.grafana.net` in AWS `eu-central-1` (the name says `eu-west-2`; the address is Frankfurt's); `api.payflows.io` and `payflows-app.auth.eu-west-1.amazoncognito.com` in AWS `eu-west-1` |
| fronted by Cloudflare | `u.expo.dev`, `xlnswexlackcxwmjmcth.supabase.co`, `levelang.app`, `api.openai.com`, `api.mistral.ai`, `api.resend.com`, `api.featherless.ai`, `connect.composio.dev` |
| fronted by Google or Amazon | `aiplatform`, `oauth2` and `generativelanguage.googleapis.com`, `api.elevenlabs.io` (Google); `huggingface.co`, `app.payflows.io` (CloudFront) |
| the address's holder, per the registry | `api.gradium.ai` (Scaleway SAS), `api.anthropic.com` (Anthropic, PBC), `overpass-api.de` (Hetzner Online GmbH), `callable-m07nokyo.livekit.cloud` (LiveKit), the Fly.io names (`levelang-backend-staging.fly.dev`, and five `levelang.app` names whose CNAME is a `fly.dev` app), the Vercel names of `afterflow.stream` |
| no such name | `levelang-backend.fly.dev`, the production address `levelang-app` names |

`api.gradium.ai` is the one move-together writes. Gradium's own pages list AWS and Scaleway as hosts and
do not say which serves which name; the read shows this name answering from Scaleway's block on that
day, and no region.

Two more were read on 9 December 2026, the provider addresses the constructed Praxanto example writes:
`bedrock-runtime.eu-west-3.amazonaws.com` answers in AWS `eu-west-3`, as its name says, and
`cloud.langfuse.com` is an alias of an AWS load balancer and answers in AWS `eu-west-1`.

## Rebuild it

The store is built by reading repositories as data:

```bash
uv run python -m scan demo-repos/* --store rebuilt.rl
```

`demo-repos/` is not committed. Of the 15 repositories in `stack.rl`, eight are public and seven are
not (five levelang repos, a teammate's private repo, and one that exists only locally), so a clone
cannot rebuild the full store. It can rebuild the public part:

```bash
mkdir -p demo-repos && cd demo-repos && for r in move-together edth-hackathon mistral-hackathon launchpilot par-hack-game hexa-devday-hackathon levelang-mcp levelang-voice; do git clone --depth 1 https://github.com/beverage/$r; done; cd ..
```

With those eight the scan writes about 2,100 nodes in under 2 seconds, replays the ClickHouse fact
(its repository is among them), and marks the 49 questions about absent repositories "settled by the
scan". The repositories may have moved on since they were scanned, so counts can differ from the
committed store. Use `--store rebuilt.rl` as above: the default, `stack.rl`, would overwrite the
committed store.

For an agent session, build the live store instead and reconnect the MCP server:

```bash
uv run python -m scan demo-repos/* --store stack.live
```

## Limits

- **Fallbacks are not subtracted.** Query 2 lists what can reach an organisation and flags a documented
  local alternative. A switch in the code (`MODEL_PROVIDER` choosing stub, gateway or Bedrock) is
  recorded as equal uses, not as alternatives.
- **A download says what is fetched, not when.** Whether the file is fetched at install, at build or
  in a user's browser is not modelled, and an SDK import always counts as a call.
- **Whether a deployment is live is not in the code.** A deploy config is reported as a deployment,
  and an account read adds what was running for the accounts read (two Fly.io organisations and one
  Vercel team so far).
  `edth-hackathon` still carries its `vercel.json`; its decision log says the site was paused on
  23 November. The flag is right about what the repository is set up to do and silent on whether it
  is running today.
- **A DNS answer is one asker's answer on one day.** The same name can answer from another region for
  another asker, or later. Anycast and CDN fronts show no region at all, which hides most API hosts
  (eight of the 30 read sit behind Cloudflare). A registry's holder says whose address it is, not
  where the machine stands.
- **Regions are accepted only as codes of four clouds** (AWS, Google Cloud, Fly, Vercel). A provider's
  own region name (`do-fra`, "EU cloud") cannot be recorded yet.
- **Known wrong edges:** `launchpilot`'s Kafka is mapped to self-hostable Apache Kafka although its
  README says Aiven for Apache Kafka. `mistral-hackathon` runs Langfuse locally in Docker, yet 7 files
  are attributed to Langfuse Cloud from an empty setting.
- **A call to another repository reaches everything that repository reaches.** Which request needs
  which provider is not modelled.
- **Several incorporations are not stated by any source read** (OpenAI, ElevenLabs, LiveKit and
  others). They are listed apart, not counted under the lens, and each is an open question.
- **Two group parents are inferred**, Supabase, Inc. and Aiven Oy, from filings and registers. No page
  read states the ownership outright. The seed rows say so.
- Exit cost and per-service fact cards are designed and not built.

## Layout

| Path | What |
|---|---|
| `stack.rl` | The committed Relate store |
| `seed/providers.toml` | Outside facts: services, organisations, hidden hops, clouds and regions, each with source and date |
| `scan/` | Reads repositories into the store: lockfiles, imports, settings, hostnames, deploy configs |
| `memory/` | Questions, checked facts and recorded searches; `journal.jsonl` is the replayable record |
| `queries.py` | Exposure, what-if, memory and account queries |
| `account/` | Reads a provider account read-only; `snapshots/` holds each read, replayed by every scan |
| `resolve/` | Reads where a hostname answers from public DNS and published address ranges; `reads/` holds each read, replayed by every scan |
| `pages.py`, `index.template.html`, `index.html` | The page: What breaks and Where it runs, two views |
| `blast.py`, `map.py` | The data of each view |
| `blast.html`, `map.html` | The old addresses, kept as redirects to their view |
| `.claude/skills/sovereignty-analyst/SKILL.md` | The agent's prompt |
| `.mcp.json`, `agent/relate-mcp.sh` | The read-only MCP server |
| `Dockerfile`, `fly.toml`, `hosted/start.sh` | The hosted version: the store read-only, the pages and the Query API on one port |
| `hosted/aura_copy.py`, `hosted/aura-scope.cypher` | The copy to Neo4j Aura |
