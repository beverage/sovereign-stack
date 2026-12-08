# Demo script: Tuesday 8 December 2026

Every command below was run, and every page view opened, at 15:25 to 15:30 Paris against `stack.rl`
as rebuilt at 15:21 (uncommitted: 15 repositories, 5,703 nodes, 18,037 relationships, with workspaces
and a Vercel read). Other sessions are still changing `queries.py`, the pages and the store. If the
store is rebuilt again, run "Figures that move" (end of this file) before going on stage.

Both pages were regenerated at 15:26 from that store and now agree with the terminal (Cloudflare: 5
repositories behind 8 hostnames on both). If the store is rebuilt again, regenerate them too:
`uv run python blast.py`, then `uv run python map.py`.

## Constraints

| What | Value | Where read |
|---|---|---|
| Slot length | **Not stated anywhere.** Written for 3:00, with a 1:30 cut and a 5:00 extension marked. | Earlier handoff, section 13 lists "demo length" as open; section 0b gives no length |
| Format | Not stated (live, slides, video, questions). Agenda: "Check back later". Script assumes live, one laptop, a browser and a terminal. | Earlier handoff, 0b |
| Judging rounds | 21:00 and 21:30. Submission 20:30, "operationally soft": judges score what exists when they look. | Earlier handoff, 0b (the rounds were not visible signed out, 0c) |
| What is scored | Four criteria, each 1 to 5, no weights: **Functionality & Prototype** (working prototype using graph technology for AI agents); **Innovation & Graph Integration** (novel memory structures score highest); **Theme Alignment: Graph-Powered AI Agents** (graphs for agent context, memory, reasoning); **Real-World Impact & Potential**. | Earlier handoff, 0b |
| Devpost, later | 1 to 2 minute video. Relate and connected context 30, functionality 25, usefulness 20, docs 15, creativity 10. | Earlier handoff, section 2 |

Two pulls in opposite directions, and how the script settles them: the field review says lead with the
domain, not with evidence paths. Three of today's four criteria score the agent and its memory. So the
domain opens (beats 1 and 2) and the memory closes (beat 5), where it is the last thing a judge hears.

## Screens to have ready

| Tab | What | Link |
|---|---|---|
| T1 | What breaks: Amazon, one project | `blast.html#org=Amazon&repo=move-together` |
| T2 | The map, one project | `map.html#repo=move-together` (the lens is still chosen with keys 1, 2, 3) |
| T3 | Fallback for beat 3, and optional beat A | `blast.html#org=Anthropic` and `blast.html#org=Cloudflare` |
| Term | Terminal at the repository root, large type, about 160 columns wide, the five commands in history | |

Bands on the What breaks page draw in over about three seconds. Wait for them before speaking.

## The script (3:00; about 360 words spoken, 2:25 at a measured pace, the rest is clicks and commands)

### 0. Opening · 0:00 to 0:15 · T1 already on screen

> Every product stands on other companies' services. If one of them goes away, what stops? And who is
> that company? I scanned fifteen of my own repositories: seven hackathon projects and one real product.

### 1. The hidden hop · 0:15 to 0:50 · T1

Click the band between **Qovery AI gateway** and **Amazon Bedrock**.

> One hackathon project. The question: what if Amazon goes dark? Six files reach Amazon, by three
> routes. One is written in the code: an import of the Bedrock SDK. This one is not. The code calls a
> gateway run by a French company. That it ends at Amazon comes from one comment, line eight of the
> project's own example settings file. Which Amazon region? Nobody wrote it down, so it stays a question.

They see: `6 files reach it · 68 more behind them, through imports · 3 open questions on the path`, then
in the side panel:

```
Qovery AI gateway → Amazon Bedrock
"The model: Claude on Amazon Bedrock through the hackathon gateway". The AWS region behind the gateway is not stated anywhere.
github.com/beverage/move-together .env.example:8, read 2026-11-28
```

Shows two setting names from the public repository's example file (`HACKATHON_AI_KEY`,
`HACKATHON_AI_BASE_URL`).

### 2. Whose is it? · 0:50 to 1:25 · T2

Press **2**, then **3**, then click the label **Supabase, Inc.**

> Same project, its database: Supabase. Whose is it? Who you sign with: a company in Singapore.
> *(press 3)* Who controls it: a parent incorporated in the United States. And from the last screen:
> it runs on Amazon's cloud. Three answers. The tool shows all three and picks none. Which
> one matters is your lens, and the lens is written on the screen.

They see, lens 2: `Supabase Pte. Ltd. · Singapore` and `4 sign with an EU entity · 3 sign with one outside
the EU`. Lens 3: `2 parent incorporated in the EU · 5 parent incorporated outside the EU`, and the panel:

```
Supabase, Inc.: incorporated in US; office: Singapore (business address in the SEC record (65 Chulia Street, Singapore)).
Customers sign by default with Supabase Pte. Ltd. (SG).
```

Careful: under lens 3 the parent's pin stays in Singapore (its filed business address). Say
"incorporated in the United States" and point at the panel, not at the pin.

### 3. One chain across repositories · 1:25 to 1:50 · Terminal

```bash
uv run python queries.py --only what-if --org "Anthropic" | tail -8
```

> Now the real product: seven repositories that call each other. What if Anthropic goes dark? A hook in
> the mobile app. Four imports. A call into the backend, which is another repository. Its model client.
> Anthropic. One query over one graph, a quarter of a second.

They see (measured 0.24 to 0.26 s for the whole command, three runs):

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

Shows one setting name from a private repository (`ANTHROPIC_API_KEY`), and levelang file paths.

### 4. A dependency no code mentions · 1:50 to 2:15 · Terminal

```bash
uv run python queries.py --only what-if --org "Cloudflare" | head -15
```

> Code is one witness. A provider account is another. I connected a DNS account, read-only. Cloudflare:
> no file in any repository names it. Yet it is in front of five of them, behind eight hostnames, and one
> sends every request through it.

They see `no file in the scanned code calls it`, then eight lines under `In front of it` (six for
levelang, two for `par-hack-game` through `afterflow.stream`), of which:

```
      levelang-website: levelang.app -> app levelang-website; requests pass through it; evidence DNS record in the zone levelang.app: Cloudflare API v4, read 2026-12-08
```

Shows levelang hostnames and app names, and the owner's quoted statement about `afterflow.stream`.

### 5. What it does not know · 2:15 to 2:45 · Terminal

```bash
uv run python queries.py --only memory | head -10
```

```bash
uv run python queries.py --only what-if --org "Amazon" --repo mistral-hackathon | tail -4
```

> The same graph is the agent's memory. Wherever the scan could not name a region, an operator or a
> country, it opened a question: eighty of them. Seventy-nine are still open, and it says so. One is
> closed. The agent found a line in a project's own documents, code checked the quote against the file,
> and that project's answer changed: eleven files now sit in an Amazon region.

They see:

```
  80 questions on record: 79 open, 1 closed
  still open, by kind: 44 region, 22 operator, 8 incorporation, 5 open
```

```
      mistral-hackathon: ClickHouse Cloud in eu-west-1 (Ireland), 11 files; docs/where-things-are.md:16: "| ClickHouse Cloud | Remote, AWS `eu-west-1` |"  [found by the agent, quote checked against the file]
```

### 6. Close · 2:45 to 3:00 · leave the terminal up

> One embedded Relate file holds all of it: code, providers, accounts and memory, in one query language.
> It shows who stands behind your stack, and leaves what it cannot prove as a question. What you do about
> it is yours.

## Cut to 1:30

Beats 0, 1 and 2 as written (drop "Which Amazon region…" and the last sentence of beat 2), then one line
over T1 and the close:

> Where it could not name a region, an operator or a country, it opened a question: eighty, seventy-nine
> still open. One embedded Relate file holds the code, the providers and that memory.

## Extend to 5:00

Add in this order, after beat 4.

**E1. The account disagrees with the code · 35 s**

```bash
uv run python queries.py --only account | sed -n '18,19p;25,27p;35,36p'
```

> The same read of a hosting account. This app is declared in Paris: one of its two machines runs in
> Amsterdam. This backend runs a different commit from the code I scanned. And this app is in the
> account, and no repository declares it.

They see `in cdg x1, ams x1` and `differs: the deploy config names cdg; machines run in ams, cdg`;
`built from commit d40d0db01d00 … the scan read 6c1252137d3a`; `levelang-datadog-staging … declared by no
scanned repository`. **Do not run `--only account` without the `sed`:** from the line "Settings the code
reads on the way to a provider" (line 63) it prints nearly fifty setting and secret names, and lines 6
and 9 print the start of the Cloudflare and Vercel account identifiers.

**E2. How Relate is used · 30 s**

```bash
relate info --database ./stack.rl | sed -n '1,11p'
```

```bash
relate query "MATCH (q:Question {status: 'open'}) RETURN q.kind, count(*) AS n ORDER BY n DESC" --database ./stack.rl --read-only --mode table
```

> No server. One file in the repository: 5,703 nodes, 18,037 relationships. The agent reads it over MCP,
> read-only, and cannot write a query at all. Its one way to add a fact is a command that refuses unless
> the quote is on the line it names.

They see `layout: .rl bundle`, `nodes … 5703`, `relationships … 18037`, then region 44, operator 22,
incorporation 8, open 5.

**E3. Ownership has dates · 25 s · only if you will say the caveat**

```bash
uv run python queries.py --only what-if --org "ClickHouse, Inc." --repo mistral-hackathon --as-of 2025-12-31
```

Then the same without `--as-of`. They see `Distinct files … mistral-hackathon 5`, then `12`.

> Langfuse was a Berlin company until ClickHouse acquired it on 16 January. Ask as of last December:
> five files. Ask today: twelve.

Caveat: the seven Langfuse files are a known wrong attribution (README, Limits: the project runs
Langfuse locally). Today's chain line also still reads `Langfuse Cloud -> Langfuse`.

## Optional beats: rechecked at 15:30, A again after the pages were regenerated

None of these is in the timed script above. A, B and D pass their checks (D from the terminal only); C is still not in the store.

| | Status at 15:30 | Adds | Slots in | Check before using |
|---|---|---|---|---|
| **A. What sits in front, drawn** | **Usable.** On the regenerated page `blast.html#org=Cloudflare` reads `5 repositories behind it · 8 hostnames lead to their apps · 1 passes requests through it`, with a double line through each hostname, solid only for `levelang.app`, and `par-hack-game` behind the two `afterflow.stream` names. | Beat 4 as a picture | Replaces the terminal in beat 4 (T3); the spoken line is unchanged | Open the link and wait about four seconds for the lines to draw. The counts must read 5, 8 and 1, the same as the terminal. Lower in the side panel, the `afterflow.stream` entries print the Vercel DNS target they point at (a long identifier-like name): do not scroll there. |
| **B. Workspace switch** | **Usable.** The store holds Levelang (7 repositories), Hackathons (8) and Reference stack (0); `--workspace` works; both pages have a workspace list and take `#ws=…`. | The product and the hackathons as two stacks over one store; a call between them is kept and named | The turn from beat 2 to beat 3, 10 s | `uv run python queries.py --only workspaces` lists Levelang and Hackathons. `blast.html#org=Anthropic&ws=levelang` reads `Showing the workspace Levelang: 7 repositories`, `2 files reach it · 53 more behind them · 1 open question`, and "Called from another workspace" with two probe scripts from Hackathons. Beat 3's eight lines are the same with `--workspace levelang`. The workspace list also offers "Reference stack (constructed example) · 0 repositories": do not pick it. |
| **C. Constructed reference stack** | **Not usable.** No `praxanto-*` repository is in the store; the workspace exists and is empty. An untracked `fixtures/reference-stack-b/` has appeared. | A chain through four services (web, gateway, booking, billing, then Payflows, Amazon Cognito, Amazon). The real repositories only go one call deep. | After beat 3, 20 s. First words: "This next one is a constructed example, a fictional company, built to show depth." | The six repositories scanned into the store shown, the Cypher in the shared note `reference-stack.md` returning exactly one row, and a `queries.py` what-if printing the four-service chain (the fixture session's note says it follows one call today). Scanning it adds six repositories and eleven questions, so beats 0 and 5 would say 21 and 91. |
| **D. `afterflow.stream` and Vercel** | **Usable from the terminal only.** The tie is in the store from a read of the Vercel account, with the owner's statement beside it. The What breaks page does not draw it: `#org=Vercel&repo=par-hack-game` falls back to all projects and shows only `edth-hackathon` and `payflows-hackathon`. It does show `par-hack-game` behind Cloudflare (beat A). | A second dependency no code mentions: `par-hack-game` declares no deployment, and runs on Vercel | After beat 4, 15 s | The command below must print the `par-hack-game` line with "the account shows the project". |

**D, if used:**

```bash
uv run python queries.py --only what-if --org "Vercel" --repo par-hack-game | tail -3
```

> Those last two lines are a hackathon game. Its code declares no deployment at all. The DNS account
> points its domain at Vercel, and a read of the Vercel account confirms the project.

They see:

```
      par-hack-game: project par-hack-game, ready; no file in the code declares it; evidence the account shows the project par-hack-game, built from beverage/par-hack-game per the project's git link: vercel CLI 64.2.0 (vercel api, GET only), read 2026-12-08; the owner also said on 2026-12-08: "afterflow.stream is the gaming hackathon"
```

**B, if used**, over T3 on `blast.html#org=Anthropic&ws=levelang`:

> One store, two workspaces: the hackathons you just saw, and a real product. Only its own files are
> counted; a call that crosses between them is kept and named.

## If something fails

- **Terminal fails:** every beat has a page. Beat 3: T3 `blast.html#org=Anthropic`, side panel "The
  longest chain, end to end" (it also lists `404-brainnotfound` under "Set aside"). Beat 4:
  `blast.html#org=Cloudflare` (5, 8 and 1, as in the terminal). Beat 5: T1 shows "3 open questions on the path" and a "?" above the bars they concern.
- **A page fails or a link opens on the wrong selection:** both pages are single files with no network
  requests. Pick the organisation and project from the two lists. Or run beats 1 and 2 from the terminal:
  `uv run python queries.py --only what-if --org "Amazon" --repo move-together` (0.16 s), and for beat 2
  point at the `Supabase -> AWS -> Amazon` lines and say the Singapore and United States facts from the
  panel text above.
- **Everything fails:** the README carries the same outputs. Read beats 1 and 3 from it.

### Pre-flight, ten minutes before

1. `ls -l stack.rl blast.html map.html`: if the store is newer than 15:21, run "Figures that move"; if
   the pages are older than the store, regenerate them.
2. Open T1, T2, T3 fresh. T1 must read `move-together` and `6 / 68 / 3`. If a `file://` link opens on
   "All projects", choose from the lists (the `#` links were checked over `http://127.0.0.1`, not `file://`).
3. T2: it must open on move-together. Press 2, 3, click **Supabase, Inc.**, then press 1 to reset.
4. Run the five script commands once, in order, so they are in history and warm.
5. Terminal: large type, wide enough that the chain lines do not wrap.
6. Decide on A to D now, with their checks. Not on stage.
7. The project lists and some views name `404-brainnotfound`, a teammate's private repository. Decide
   whether that is fine in the room. T1 and T2 scoped to move-together do not show it in the picture.
8. Close everything else: `HANDOFF.md`, `account/snapshots/`, any terminal that printed the full account
   output.

## Questions likely from the judges

1. **How much of the provider knowledge is hand-kept?** All of it: `seed/providers.toml`, one row per
   group parent, each with its source and the date it was read. Two parents, Supabase, Inc. and Aiven Oy,
   are inferred from filings, and their rows say so.
2. **What can the scan not read?** It reads lockfiles, imports, setting names, hostnames and deploy
   configs as data; it never runs code or opens a real `.env`. So it cannot say whether a deployment is
   live, which request needs which provider, or which fallback would hold: fallbacks are not subtracted.
3. **What about a provider that is not in the seed?** It is not guessed. The setting shows as unknown and
   opens a question: 22 of those are open today, and a vendor's word in a variable name never attributes
   by itself.
4. **Why a graph and not a table?** The answers are paths of unknown length across repositories: imports,
   a call into another repository, provider hops, dated ownership. That is one query here, and the open
   questions sit on the same paths, so "what is unknown on this answer" is one more pattern, not a join
   between two systems.
5. **Where is the agent?** Claude Code with one prompt file and Relate's read-only MCP server, both in
   the repository. Its only write path refuses a fact unless the quote is on the named line of the
   scanned file; one fact is on record so far.
6. **Is anything in it known to be wrong?** Yes, and the README lists it: one project's Kafka is mapped to
   self-hosted Kafka though its README says Aiven, and seven files are attributed to Langfuse Cloud for a
   project that runs Langfuse locally. One hop, Anthropic API to Claude models, has no source in the seed.
7. **Does it say what is sovereign, or what to move to?** No. It states its lens on screen, names no
   alternatives, and lists apart the companies whose incorporation no source read states (OpenAI,
   ElevenLabs, LiveKit and five others) without counting them.
8. **How real is the account layer?** Two Fly.io organisations and two Cloudflare zones, read today,
   read-only, names only. The map shows none of it yet, account findings do not open questions, and mail
   routing found in DNS is printed but is not an edge.

## Taglines: three options for Alex

1. Who stands behind your stack, and what stops without them.
2. Your dependencies have owners. See who, where, and how deep.
3. What your code depends on, and who controls it.

## In, cut, optional

| Candidate | Decision | Why |
|---|---|---|
| The hidden hop | **In, first** | The strongest moment the field review names; one click shows it with its evidence line. |
| Supabase's three answers | **In, second** | The second named moment; it is where "surface, don't judge" becomes visible without being said. |
| Long chain across repositories | **In** | The one beat that answers "why a graph", in 25 seconds and 0.25 s of query time. |
| Dependency no code mentions (Cloudflare) | **In** | A provider and jurisdiction finding, not a code finding; shows the second layer of evidence in one command. |
| Unknown stays unknown | **In, last** | Three of four criteria score the agent and its memory; common in the field, so it closes instead of leading. |
| Account disagrees with the code | **Optional (E1)** | True and concrete, but about operations more than about who controls what; and its full output shows setting names. |
| How Relate is used | **Optional (E2)**; one sentence in the close | The room is Neo4j's, but a file listing is not a moment. The close carries the point. |
| The date lens | **Optional (E3), leaning cut** | The 5 to 12 change rests on an attribution the README lists as wrong. |

## Figures that move if the store is rebuilt

| Figure in the script | Command that prints it |
|---|---|
| 15 repositories; 5,703 nodes; 18,037 relationships (E2) | `relate info --database ./stack.rl` |
| 6 files, 68 behind, 3 open questions (beat 1) | `uv run python queries.py --only what-if --org "Amazon" --repo move-together` |
| The eight chain lines (beat 3) | `uv run python queries.py --only what-if --org "Anthropic" \| tail -8` |
| 5 repositories, 8 hostnames, 1 passes through (beat 4) | `uv run python queries.py --only what-if --org "Cloudflare" \| head -15` |
| 80 questions, 79 open, 1 closed; 11 files (beat 5) | the two beat 5 commands |
| Line numbers 18, 19, 25 to 27, 35, 36 (E1) | `uv run python queries.py --only account \| grep -n ""` |
