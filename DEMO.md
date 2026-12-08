# Demo script: sovereign-stack

Tuesday 8 December 2026. Rebuilt between 16:42 and 16:55 Paris around an agent that grows the graph
from one lead. Every command below was run, and every figure read, against the committed store
(`stack.rl` at `b90004a`: 5,864 nodes, 18,365 relationships, 24 repositories) and against the two
recorded agent runs under `runs/`. The live run was rehearsed once, into a scratch store that has since
been deleted.

At 16:52, at Alex's request, another session rebuilt `stack.rl` and both pages, uncommitted: the two constructed workspaces
are now shown as "Praxanto (constructed example)" and "Flanova (constructed example)"; their keys
(`reference-stack`, `reference-stack-b`) and every count are unchanged. The figures in the last table
were read again against that store at 16:53 and all hold.

If you read nothing else:

1. Open on one page for 25 seconds, then give the agent the floor: paste the prompt, read the lead aloud,
   and talk over the run. It took **65 seconds** in rehearsal and stopped after three moves.
2. The agent **answered no question today**. It found the stack and listed what stays open. Say so before
   a judge asks; it is the stronger claim.
3. If the live run stalls, one command replays the recorded run in under a second with no model. Say
   aloud that it is the recording.

## Constraints

| | |
|---|---|
| Slot | Not stated in any source. Written for 3:00, with a 1:30 cut and a 5:00 version. |
| Judging | Four criteria, 1 to 5, unweighted. Three of the four score the agent and its graph memory. |
| Never say | "blast radius". "Sovereign" as a verdict. Any alternative vendor. "Nothing is there". |
| Always say | Which lens is on screen. "Constructed example" before Praxanto. "Saved read, dated today" for account data. "Nobody has looked" for a gap. |
| In the room | Screens that show identifiers are flagged below with **[room]**. Nothing here shows a secret value. |

## How the time is split, and why

| Version | Opening on the domain | The agent | Close and the rest |
|---|---|---|---|
| 3:00 | 0:35 | **2:15** | 0:10 |
| 5:00 | 1:15 | **3:00** | 0:40 |
| 1:30 | 0:28 | **0:55** (replayed, not live) | 0:07 |

The opening stays because the room has to know what the graph is a graph of before an agent growing it
means anything, and one page does that in 25 seconds. Everything after goes to the agent because three
of the four criteria score it, and because the rehearsed run is short enough to sit inside a three-minute
slot with speech over it. The 1:30 cut has no room for a 65-second run, so it replays the recording and
says so.

## Screens to have ready

Serve the static pages and the live pages on two ports. The static pages are the fallback, so they must
not depend on the live server.

```bash
python3 -m http.server 8766 --bind 127.0.0.1
```

```bash
uv run python serve.py --store runs/stage.live
```

| Tab | Address | Shows |
|---|---|---|
| **S1** | `http://127.0.0.1:8766/index.html#view=breaks&ws=hackathons&org=Amazon&repo=move-together` | Static. Opening. |
| **S2** | `http://127.0.0.1:8766/index.html#view=where&ws=hackathons&repo=move-together&lens=runs` | Static. 5:00 version only. |
| **L1** | `http://127.0.0.1:8765/#view=breaks` | Live, follows `runs/stage.live`. Empty until the agent starts. |
| **Agent** | A Claude Code session in the repository, prompt pasted and not yet sent | |
| **Terminal** | A shell in the repository | |

S1 and S2 are the two views of one page, What breaks and Where it runs; the tabs at its top switch
between them and keep the workspace and project. S2 names `lens=runs` because the script opens the map on
Runs in; the page itself opens on Controlled by. The old addresses `blast.html` and `map.html` still work:
each sends its link on to the view it was.

Every static address carries `ws=`. Without it the pages open on "All workspaces", which mixes the two
constructed stacks with the real repositories. The live page needs no `ws=`: a grown store holds only
what the agent reached.

Arrange L1 beside the Agent window before you start. The bands on every page animate in over about four
seconds; wait for them before speaking over a page.

## The script (3:00)

### 0. Opening · 0:00 to 0:10 · S1 already on screen

> Every team here depends on companies it never chose. This shows which ones, through what, and on whose
> word. It gives no verdict and suggests no replacement.

### 1. What it is a graph of · 0:10 to 0:35 · S1

> One of my own hackathon repositories. Ten files reach Amazon, by four routes. One is an import. The
> other three sit behind something else: Supabase, Gradium, and a model gateway.

Click the bar **Qovery AI gateway**.

> Each has its file and line. Sixty-eight more files import those ten. And four questions on that path
> are open: the page lists them instead of guessing.

They see: `10 files reach it · 68 more files import their way to them · 4 open questions on the path`,
then the panel `Qovery AI gateway · hosted service, Qovery (BIRDSIGHT SAS) · 1 file on the path to
Amazon`, with `q38` and `q76` under "Not evidenced" and `apps/web/src/server/model.ts` under "Evidence".
**[room]** The evidence lines show setting names from the repository's `.env.example`
(`HACKATHON_AI_BASE_URL` among them); names only, no values.

### 2. The lead · 0:35 to 1:50 · Agent, with L1 beside it

> That came from scanning everything up front. Now the other way round. The agent gets what is known
> about providers and one lead: a domain name. No repository.

Send the prompt, and read it aloud as it goes:

```
Follow agent/stack-scout/SKILL.md. The lead is the domain afterflow.stream. Your budget is six moves. Build the store in runs/stage.live with the journal runs/stage.jsonl. Before each move, say which frontier entry you chose and why. When you stop, say where nobody has looked. Leads only: leave the questions open.
```

While it works (65 s in rehearsal; the three moves landed in the first 35 s):

> The graph keeps its own to-do list: a domain nobody has read, an account that is named and unread, an
> app that is called and that nobody deploys. The agent picks the next entry and says why. Code does
> every read and every check. The agent can read the graph and never writes to it.

As the moves print, and as L1 fills in:

> Move one: the domain, from a DNS read saved today. Cloudflare answers the name, and the record points
> at Vercel. Move two: the saved Vercel read holds a project that lists this name, built from a
> repository. Move three: that repository, read as data. Gemini, Gradium, and behind Gradium, Scaleway
> and Amazon. Three moves, and it stops: nothing is left that it may follow.

They see, in the Agent window, one line of reasoning before each move, then:

```
m1 read-zone     afterflow.stream
m2 read-account  vercel:39fc4845
m3 scan-repo     par-hack-game
```

and on L1: `Read from the store stage.live`, the list "Moves so far in this store" growing from `m0` to
`m3`, then the bands `par-hack-game · 7 → Gradium · 7 → AWS · 7 → Amazon · 7` with
`7 files reach it · 5 more files import their way to them · 1 open question on the path`.
**[room]** The moves print the Cloudflare account id `1fce8a17`, the Vercel team id `39fc4845` and the
public DNS target `88544ee5a6b49de7.vercel-dns-017.com`. The two ids are what `queries.py --only account`
already prints. Your call whether they go on the projector.

**If the third move has not printed by 1:45 on the clock**, stop waiting and go to "If something fails".

### 3. How do you know? · 1:50 to 2:10 · Terminal

```bash
uv run python -m lead trail "Amazon" --store runs/stage.live
```

> Ask it how it knows, and the answer is a path in the graph, from the lead: the domain, the DNS read,
> the Vercel read, the repository, one file and line, Gradium, Amazon. The last hop the agent did not
> find. It is provider knowledge, from Gradium's own pages, with its date.

They see (0.14 s):

```
Amazon is reached from 1 repository:
  par-hack-game: scripts/check-ai.js:45 (env GRADIUM_API_KEY) uses Gradium, which leads on to AWS  (and 8 more)
found by these moves, from the first lead:
  m0  lead          the hostname afterflow.stream
  m1  read-zone     afterflow.stream  <- m0
  m2  read-account  vercel:39fc4845  <- m1
  m3  scan-repo     par-hack-game  <- m2
```

with the reason and the evidence under each move. In the 5:00 version, type the question to the agent
instead (13 s in rehearsal for "How do you know about Scaleway?").

### 4. Against the full scan, and where nobody has looked · 2:10 to 2:30 · Terminal

```bash
uv run python compare.py runs/stage.live --workspace hackathons --repo par-hack-game --journal runs/stage.jsonl | tail -6
```

> Against the full scan of that repository, committed today: thirty of thirty, from one lead and three
> moves. And it answered no question. Four are open, by name: where Gradium runs for this repository,
> who holds Scaleway's shares. Nobody has looked. Any other project in that Vercel team: not read.

They see (0.15 s):

```
  every row together                                              30 of 30

  The agent's store also holds 9 questions (9 open), 0 checked facts and 0 recorded searches that found nothing.
  Its journal, runs/stage.jsonl: the lead is host afterflow.stream; 3 moves (1 read-account, 1 read-zone, 1 scan-repo); memory lines: 9 open.
  From one lead and 3 moves, this store holds 30 of the 30 things the key holds in this scope.
```

The "where nobody has looked" list is the last part of the agent's own closing statement; scroll the
Agent window to it if you want it on screen. Four of the nine questions rest on something the run found
(`q5`, `q9`, `q2`, `q8`); the other five came with the provider knowledge.

### 5. A deeper chain, replayed · 2:30 to 2:50 · Terminal · first to drop if you are behind

```bash
uv run python -m lead replay runs/praxanto.jsonl --store runs/praxanto-replay.live && uv run python queries.py --store runs/praxanto-replay.live --only what-if --org "Amazon" | tail -9
```

> This one is a constructed example: six invented services, written for this project. An agent run from
> this afternoon, rebuilt now from its journal, in under a second, with no model. From one repository
> and five moves: web, gateway, booking, billing, Payflows, Amazon Cognito, Amazon. It reached 79 of 89,
> and the ten it missed are one service that nothing calls.

They see (replay 0.4 s, answer 0.13 s):

```
replayed runs/praxanto.jsonl into runs/praxanto-replay.live: 5 moves, 5 repositories
nodes 222, relationships 293
  The longest chain, end to end:
      praxanto-web/apps/patient/src/main.tsx  imports
      praxanto-web/apps/patient/src/book.tsx  imports
      praxanto-web/packages/api-client/src/index.ts  calls the app praxanto-gateway  (packages/api-client/src/index.ts:2)
      praxanto-gateway/src/upstreams/booking.ts  calls the app praxanto-booking  (src/upstreams/booking.ts:1)
      praxanto-booking/app/billing_client.py  calls the app praxanto-billing  (app/billing_client.py:5)
      praxanto-billing/app/payflows.py  reaches Payflows  (app/payflows.py:7, env PAYFLOWS_CLIENT_SECRET)
      Payflows -> Amazon Cognito -> Amazon
      (from one call to the next the link is the repository the app is deployed from, not a path through its code)
```

### 6. Close · 2:50 to 3:00

> One lead, three moves, every step on record, and a list of where nobody has looked.

## Cut to 1:30

No live run. Before you start, replay the recording into the stage store, so L1 already shows it:

```bash
uv run python -m lead replay runs/afterflow.jsonl --store runs/stage.live
```

| Clock | Beat | Change |
|---|---|---|
| 0:00 to 0:08 | 0. Opening | First sentence and the last. |
| 0:08 to 0:28 | 1. S1 | No click. |
| 0:28 to 0:43 | 2. L1 | "An agent grew this at half past four today from one lead, a domain name, in three moves. This is its journal, replayed with no model." Point at the moves list on L1. |
| 0:43 to 1:03 | 3. Trail | As written. |
| 1:03 to 1:23 | 4. Compare and gaps | Use `--journal runs/afterflow.jsonl`. The line reads "4 recorded searches that found nothing" instead of 0; the rest is the same. |
| 1:23 to 1:30 | 6. Close | |

## Extend to 5:00

| Clock | Beat | |
|---|---|---|
| 0:00 to 0:15 | 0. Opening | Whole. |
| 0:15 to 0:45 | 1. S1 | As written. |
| 0:45 to 1:15 | **1b. Whose is it?** S2 | Below. |
| 1:15 to 2:30 | 2. The lead | As written. |
| 2:30 to 3:00 | 3. How do you know? | Typed to the agent: "How do you know about Amazon?" |
| 3:00 to 3:15 | **3b. The moves are in the graph** | Below. |
| 3:15 to 3:40 | 4. Compare and gaps | As written. |
| 3:40 to 4:15 | 5. Praxanto | As written, then the comparison below. |
| 4:15 to 4:40 | **5b. What the committed store does not know** | Below. |
| 4:40 to 4:55 | 6. Close | |

**1b. Whose is it?** On S2, press `3` for "Controlled by". The lens is on screen: "The group parent behind
that company, pinned at its head office and coloured by where it is incorporated." Click **Supabase, Inc.**

> Same repository, another question: who stands behind each dependency. The lens is on screen and it is
> the only one: where the group parent is incorporated. Two inside the EU, five outside. Supabase: you
> sign with a Singapore company, the parent is incorporated in the US, and both sources are on the panel
> with the date they were read.

They see: `Where the group parent is incorporated is stated for 7 of 7 dependencies in move-together: 2 in
the EU, 5 outside it.`, `2 parent incorporated in the EU · 5 parent incorporated outside the EU · 0
incorporation not stated`, the map label `Supabase, Inc. · incorporated in US`, and the panel `Supabase,
Inc.: incorporated in US; office: Singapore … Customers sign by default with Supabase Pte. Ltd. (SG).` The
pin is the head office the SEC record gives, in Singapore, and its label says where the parent is
incorporated: point at the label, not at the pin as if it were the US.

**3b. The moves are in the graph.**

```bash
relate query "MATCH (m:Move) OPTIONAL MATCH (m)-[:FROM]->(p:Move) OPTIONAL MATCH (m)-[:FOUND]->(x) RETURN m.id AS move, m.kind AS kind, m.target AS target, p.id AS follows, labels(x)[0] AS found ORDER BY m.n" --database runs/stage.live --read-only --mode table
```

> The trail is not a log beside the graph. Each move is a node, tied to the move it followed and to what
> it found. "How do you know" is a path query.

They see a five-row table: `m0 lead`, `m1 read-zone` twice (found an Account and a Zone), `m2
read-account` (Account), `m3 scan-repo` (Repo). **[room]** It prints `vercel:39fc4845`.

**5, continued.**

```bash
uv run python compare.py runs/praxanto.live --workspace reference-stack --journal runs/praxanto.jsonl | tail -2
```

They see: `From one lead and 5 moves, this store holds 79 of the 89 things the key holds in this scope.`
Without the `tail`, the rows name what is missing: `praxanto-reminders` and what follows from it.

**5b. What the committed store does not know.**

```bash
uv run python queries.py --only memory | head -12
```

> The full store: a hundred and six questions on record, a hundred and five open. One closed, by an
> agent earlier today, and only because the line it quoted was checked against the file. Six searches
> that found nothing are on record, so nobody walks them twice.

They see `106 questions on record: 105 open, 1 closed`, then `f1 answers q30 … cloud=aws, code=eu-west-1
(agent, 2026-12-08; checked against the file)` and `Searched and found nothing, on record so it is not
searched again: 6 searches`.

## Say these plainly

Each is true today. The first two belong in the spoken script; the rest are for a question, unless you
choose otherwise.

| | The fact | A line for it |
|---|---|---|
| a | In the two recorded runs the agent recorded **no checked fact**: 15 searches that found nothing (11 Praxanto, 4 afterflow), each on record so it is not walked again. The stage run, "leads only", makes no search at all. The one closed question in the committed store is the earlier one: ClickHouse Cloud's region for `mistral-hackathon`. | "It answered no question today. It found the stack, and it lists what stays open." (beat 4) |
| b | The account reads the agent folds in are **saved reads of 8 December**, each printed with its date. It makes no live read and clones nothing. A repository is "found" among those already on disk. | "A DNS read saved today", "the saved Vercel read" (beat 2) |
| c | A fact backed by a web page is not fetched again by the checker; it is stored as "not re-checked". Only a quote from a scanned file is checked against the file. | "Checked means checked against the file. A fact from a web page is stored as not re-checked." |
| d | The agent on stage is **Claude Code**. The instructions ask only for running commands and reading files. Mistral is planned for the final product; nothing in the store today was produced by a Mistral model. | **Optional, your choice:** "Today the agent is Claude Code. The instructions only ask for running commands and reading files, so the model is replaceable; Mistral is planned for the final version." |
| e | Cloudflare **only answers the name** for both `afterflow.stream` hostnames: DNS, not proxied. | "Cloudflare answers the name" (beat 2). Never "in front of" or "passes through" for this domain. |

Related, for a question about (d): Mistral's own sub-processor list, read today, names Microsoft and
CoreWeave for its API. The store shows it: `uv run python queries.py --only what-if --org "Microsoft"
--workspace hackathons | head -12` prints `Mistral API -> Microsoft cloud infrastructure -> Microsoft`
for `edth-hackathon` (4 files) and `mistral-hackathon` (2 files).

## If something fails

Every live step has a recorded or static version. Say which one you are showing.

| Step | If it fails | Do this | Say |
|---|---|---|---|
| The agent stops at a permission prompt | It waits | Approve it yourself, once. If it stops again, replay. | Nothing. |
| The agent is slow, errors, or picks nothing by 1:45 | | `uv run python -m lead replay runs/afterflow.jsonl --store runs/stage.live` (0.4 s; L1 follows within about four seconds). Then beats 3 and 4 with `--journal runs/afterflow.jsonl`. | "This is the same run, recorded at 16:33 today, rebuilt from its journal with no model." |
| L1 does not fill in, or `serve.py` is down | | Stay in the Agent window; the moves print there. Afterwards open `http://127.0.0.1:8766/index.html#view=breaks&ws=hackathons&org=Amazon&repo=par-hack-game`. | "The same repository on the page built from the full scan." |
| The trail prints nothing | The store is empty or half built | Replay as above, then run it again. Or read the trail from `runs/afterflow.md`. | |
| `compare.py` errors | | Read the line from `runs/afterflow.md`: 30 of 30, three moves. | "From the record of the run." |
| The Praxanto replay errors | | Run the answer against the store that is already built: `uv run python queries.py --store runs/praxanto.live --only what-if --org "Amazon" \| tail -9`. Or open `runs/praxanto.md`. | "Constructed example, from the store the run left." |
| No terminal, no agent | | S1, then `http://127.0.0.1:8766/index.html#view=breaks&ws=reference-stack&org=Amazon` (the page labels it "Praxanto (constructed example)"), then `runs/afterflow.md` in an editor. | "The agent's run, from its record." |
| A static page will not load | | Open the file itself: `index.html`, with the same `#…` as S1 or S2 after it. Links work from a `file://` address too (checked in Chrome). | |

A second take needs a clean start: `rm -rf runs/stage.live runs/stage.jsonl`, then restart `serve.py`.
`lead start` refuses an existing journal, and a page server left running keeps drawing the previous take
until the new store exists.

## Pre-flight, ten minutes before

**Yours alone** (no session does these for you):

1. **Allow the agent's commands** in the permission settings of the session that will run it, or it stops
   at a prompt in front of the room: `uv run python -m lead`, `uv run python -m memory`, `relate query`.
   One cold test this afternoon saw 2 of 11 `memory` commands refused; "leads only" makes no `memory`
   command, which is one more reason to use it. The rehearsal for this script ran as an agent inside a
   session that already allowed these, so it does **not** show your stage session is clear. Run the
   prompt once in the real window to find out.
2. Decide whether the two account ids and the DNS target may be on the projector (**[room]** marks above).
3. Decide whether to say line (d) unprompted.

**On the machine:**

4. `rm -rf runs/stage.live runs/stage.jsonl`. Do it again before every take.
5. Start both servers (above), **after** step 4. `serve.py` must name the stage store; without `--store`
   it follows the first of `grown.live`, `stack.live`, `stack.rl` that exists. Port 8765 must be free
   first: `lsof -nP -iTCP:8765 -sTCP:LISTEN` prints nothing. A server that was running while the store
   was deleted keeps drawing the last take; restart it.
6. Open S1, S2, L1. S1 reads `Hackathons · 8 repositories` and `10 files reach it`. L1 reads
   `Nothing has been read yet` and `Read from the store stage.live, which is not there yet.`
7. `uv run python compare.py runs/afterflow.live --workspace hackathons --repo par-hack-game --journal runs/afterflow.jsonl | tail -2`
   ends `30 of the 30 things the key holds in this scope.` That proves the fallback.
8. Paste the prompt into the Agent window. Do not send it. Font size up in both windows.

## Questions likely from the judges

1. **What does the agent decide, and what does code decide?** The agent chooses which entry of the
   graph's to-do list to follow next and says why. Code does every read and check and is the only thing
   that writes; the agent never writes Cypher that changes anything and never edits a store.
2. **Did the agent answer anything today?** No. In the two recorded runs it made 15 searches that found
   nothing, each on record so it is not repeated; the one closed question in the store is from earlier
   today, and it stands because its quote was checked against the file.
3. **Is the run live? Does it read my accounts?** The choosing is live. The account and DNS data are
   reads saved on 8 December and printed with that date; the agent makes no new read, clones nothing, and
   finds repositories only among those on disk.
4. **How is that memory, and why a graph?** Every move is a node tied to the move it followed and to what
   it found, so "how do you know" is a path from the lead. The open questions and the fruitless searches
   sit on the same paths, and the whole store rebuilds from the journal in 0.4 seconds with no model.
5. **Thirty of thirty: against what?** Against the full scan committed today, for the one repository the
   domain leads to, counted by the graph's own keys. On the constructed six-service example it is 79 of
   89, and the ten missing are one repository that nothing calls, which the run names.
6. **Which model is the agent?** Claude Code today; the instructions only ask for running commands and
   reading files. Mistral is planned for the final version, and the store shows where Mistral's own API
   runs: its sub-processor list, read today, names Microsoft and CoreWeave.
7. **Does it say what is sovereign, or what to move to?** No. It states its lens on screen, names no
   alternative, and keeps what it does not know as open questions: 105 today.
8. **What is known to be wrong or thin?** Provider knowledge is hand-kept, one row per company with its
   source and date. A fact from a web page is stored as not re-checked, only Fly apps are recognised as
   called apps, and the real repositories only go one call deep, which is why the deep chain is a
   constructed example.

## Taglines: three options for Alex

1. Who stands behind your stack, and what stops without them.
2. One lead in. A map of who you depend on.
3. What your code depends on, and where nobody has looked.

## In, cut, optional

| | What | Why |
|---|---|---|
| In | One static page of one real repository | The room needs the subject before the agent. |
| In | The live run from a domain, "leads only" | 65 s, three moves, no `memory` command to be refused, and it ends on a list of gaps. |
| In | The trail, the comparison, the gaps | They are the three claims a judge can check: evidence, completeness, honesty. |
| In, first to drop | Praxanto replayed | The only chain four services deep; it is constructed, and it costs 20 s. |
| Optional (5:00) | The ownership map; the moves as a graph query; the committed store's memory | Each is true and checked; none is needed for the agent's story. |
| Cut | The Anthropic chain across the product's repositories; the Cloudflare terminal answer; the account slice; the date lens | Still true (see the table below), but they are the scan's story, not the agent's. Use them only for a question. |
| Cut | The live map page | On the grown store it shows `0 · 0 · 2 no region in the code`: accurate and empty-looking. |
| Cut | A Praxanto run live | 5 min 50 s when measured this afternoon. |

## Figures, and what they were

Read from the committed store at `b90004a` and the recorded runs. If the store is rebuilt or a run is
recorded again, re-read these before going on.

| Figure | Now | In the 15:30 script | Read with |
|---|---|---|---|
| Nodes, relationships | 5,864 · 18,365 | 5,703 · 18,037 | `relate info --database ./stack.rl` |
| Repositories | 24: 15 real, 6 Praxanto, 3 Flanova | 15 | `queries.py --only workspaces` |
| Workspaces | 4 | 3 | same |
| Questions | 106: 105 open, 1 closed | 80: 79 open | `queries.py --only memory \| head -12` |
| Open questions by kind | 66 region, 23 operator, 8 incorporation, 8 open | 22 operator | same |
| Recorded searches, committed store | 6 | | same |
| Amazon in `move-together` | 10 files, 4 routes, 68 behind, 4 open questions | 6 files, 3 routes, 68 behind, 3 open | `queries.py --only what-if --org "Amazon" --repo move-together --workspace hackathons` |
| Amazon across Hackathons | 30 files | | S1, the organisation list |
| Map, `move-together`, Controlled by | 7 dependencies: 2 EU, 5 outside, 0 not stated | | S2, key `3` |
| Cloudflare | 5 repositories, 8 hostnames, 1 passes requests (`levelang.app`); both `afterflow.stream` names "it answers the name only" | same counts | `queries.py --only what-if --org "Cloudflare" \| head -15` |
| Praxanto (constructed example) | in the store, 6 repositories; chain to Amazon Cognito | "not usable" | `queries.py --only what-if --org "Amazon" --workspace reference-stack \| tail -9` |
| Anthropic chain, Levelang | unchanged: `levelang-app` to `levelang-backend` to Anthropic API | same | `queries.py --only what-if --org "Anthropic" --workspace levelang` |
| afterflow run | 3 moves; 30 of 30; 250 nodes, 381 relationships; 9 questions, 4 searches | new | `compare.py runs/afterflow.live …` |
| Praxanto run (constructed) | 5 moves; 79 of 89; 222 nodes, 293 relationships; 17 questions (16 open), 11 searches | new | `compare.py runs/praxanto.live …` |
| Rehearsed stage run | 3 moves; 30 of 30; 246 nodes, 377 relationships; 9 questions, 0 searches | new | measured 16:45, store deleted |

## Timings measured

| What | Time | How |
|---|---|---|
| Live run, domain lead, "leads only" | **65 s** end to end; the three moves were in the journal about 35 s after the start | One fresh agent, given only the prompt, 16:45. It ran inside a session that already allowed its commands. |
| "How do you know about Scaleway?", asked of that agent | 13 s | Same agent, one question. The harness counted no command in that turn, so whether it ran `lead trail` again or answered from the run it had just made is not established; its answer matched the trail. The terminal command is the certain version. |
| `lead trail` | 0.14 s | |
| `compare.py` | 0.15 s | |
| `lead replay`, either journal | 0.40 s | Into an existing store; the journal is not written. The live page followed within about four seconds. |
| `queries.py … what-if` | 0.13 to 0.24 s | |
| For comparison, measured by the session that recorded the runs | 2 min 43 s (domain, with four question searches and one question answered); 5 min 50 s (Praxanto) | Not re-measured here. |
