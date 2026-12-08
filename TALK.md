# The five-minute talk: the problem, then the tech

Tuesday 8 December 2026. Written for a slot of up to five minutes. At about 150 words a minute it ends
at **4:33**, which leaves 27 seconds. The first 1:33 is the problem; the rest is how it works.

[`DEMO.md`](DEMO.md) still holds the pre-flight, the fallbacks, the measured timings and the table of
figures. This file changes the order and the words, not the commands. Every figure below was read again
against the committed store and the recorded runs while this was written.

If you read nothing else:

1. **Problem first, for a minute and a half.** Two pages of your own repository, no agent yet. End on
   "nobody has looked": that sentence is what makes the agent necessary.
2. **The live run is the deep dive.** It takes 65 seconds, and what you say over it is the architecture.
   Then four terminal answers: how it knows, what it remembers, how it scores, how it replays.
3. **If the clock is past 3:35 when beat 10 ends, skip beat 11** (the replay) and say its numbers in
   one breath.

## Why this order

The four criteria are each scored 1 to 5. Three score the agent and its graph memory; one scores
real-world impact. The problem section is the only place the fourth is earned, and it is also what makes
the agent's to-do list make sense.

| Criterion | Where it is earned |
|---|---|
| Real-world impact and potential | Beats 1 to 4 |
| Functionality and prototype | Beats 5 to 7 (live), 10 and 11 (scored, replayed) |
| Innovation and graph integration | Beats 8 and 9: moves, questions, facts and dead ends as nodes |
| Theme: graph-powered agents | Beat 6: the graph's open ends are the agent's context and its to-do list |

## Never say, always say

| | |
|---|---|
| Never | "Blast radius". "Sovereign" as a verdict. Any alternative vendor. "Nothing is there". |
| Always | Which lens is on screen. "Constructed example" before Praxanto. "Saved today" for account data. "Nobody has looked" for a gap. |

## Screens

The same five as `DEMO.md`, in this order left to right. **S2 is now part of the main talk.**

| Tab | Address | Used in |
|---|---|---|
| **S1** | `http://127.0.0.1:8766/blast.html#ws=hackathons&org=Amazon&repo=move-together` | Beats 1 and 2 |
| **S2** | `http://127.0.0.1:8766/map.html#ws=hackathons&repo=move-together` | Beats 3 and 4 |
| **Agent** | A fresh Claude Code session in the repository, prompt pasted and not sent | Beats 5 to 7 |
| **L1** | `http://127.0.0.1:8765/blast.html`, beside the Agent window | Beats 5 to 7 |
| **Terminal** | A shell in the repository | Beats 8 to 11 |

The prompt, pasted into the Agent window:

```
Follow agent/stack-scout/SKILL.md. The lead is the domain afterflow.stream. Your budget is six moves. Build the store in runs/stage.live with the journal runs/stage.jsonl. Before each move, say which frontier entry you chose and why. When you stop, say where nobody has looked. Leads only: leave the questions open.
```

### The terminal commands, one search away

Paste this block into the Terminal once, before you start. It puts six commands into the shell's history
without running them, so on stage each one is `Ctrl-R`, a word, `Enter`. The order matters: it is what
makes each word find the right command.

```bash
print -s 'uv run python -m lead replay runs/praxanto.jsonl --store runs/praxanto-replay.live && uv run python compare.py runs/praxanto-replay.live --workspace reference-stack --journal runs/praxanto.jsonl | tail -2'
print -s 'uv run python compare.py runs/afterflow.live --workspace hackathons --repo par-hack-game --journal runs/afterflow.jsonl | tail -2'
print -s 'uv run python -m lead replay runs/afterflow.jsonl --store runs/stage.live'
print -s 'uv run python -m lead trail "Amazon" --store runs/stage.live'
print -s 'uv run python queries.py --only memory | head -12'
print -s 'uv run python compare.py runs/stage.live --workspace hackathons --repo par-hack-game --journal runs/stage.jsonl | tail -2'
```

| Beat | Search for | Finds |
|---|---|---|
| 8 | `trail` | The trail behind Amazon, in the store the agent grew |
| 9 | `memory` | What the committed store remembers |
| 10 | `compare` | The agent's store against the full scan |
| 11 | `praxanto` | The Praxanto run replayed, then scored |
| Fallback, beat 7 | `afterflow` | The recorded run replayed into the stage store |
| Fallback, beat 10 | `afterflow.live` | The recorded run against the full scan |

`print -s` was checked in a bare zsh, not in your stage terminal, and `Ctrl-R` behaves differently if a
fuzzy finder has taken it over. After pasting, try `Ctrl-R trail` once and press `Ctrl-C` to leave it. If
it does not find the command, paste each one from this file instead.

## The talk

Clock times assume about 150 words a minute and three seconds for each click, key or command.

### Part one: the problem · 0:00 to 1:33

#### 1. The question · 0:00 to 0:18 · S1 already on screen

> Every team in this room depends on companies it never chose. So here is a question most of us cannot
> answer about our own product. If one of those companies became unavailable tomorrow: what breaks, how
> deep does it go, and who controls it?

#### 2. Your dependency list will not tell you · 0:18 to 0:46 · S1

> Your dependency list will not tell you. This is one of my own hackathon repositories. Ten files reach
> Amazon, by four routes. One is an import. The other three sit behind something else: Supabase,
> Gradium, and an AI gateway.

Click the bar **Qovery AI gateway**.

> Every hop has its file and line. And each question mark is where the evidence runs out: four open
> questions on this one path.

They see: `10 files reach it · 68 more behind them, through imports · 4 open questions on the path`, then
the panel for the gateway with `q38` and `q76` under "Not evidenced". **[room]** The evidence lines show
setting names from the repository's `.env.example`; names only.

#### 3. Three questions, three answers · 0:46 to 1:16 · S2

Switch to S2. It opens on "Runs in".

> And "where is it" is three questions: where it runs, who you sign with, who controls it. Where it
> runs: this code names one region, Paris. Six dependencies name none, and nothing is placed by guess.

Press `3`.

> Who controls it: the same seven, by where the group parent is incorporated. Two in the EU, five
> outside. A stated lens, not a verdict.

They see, on "Runs in": `1 run in the EU · 0 run outside the EU · 6 no region in the code`, one pin on
Paris. On "Controlled by": `2 parent incorporated in the EU · 5 parent incorporated outside the EU · 0
incorporation not stated`, with lines from Paris to Seattle and Singapore.

#### 4. Nobody has looked · 1:16 to 1:33 · S2

> For most of this, the honest answer is that nobody has looked. A spreadsheet cannot say that. A graph
> can: the unknown is a node, an open question, on the path it affects. And that list is what an agent
> needs.

### Part two: how it works · 1:33 to 4:33

#### 5. One lead · 1:33 to 1:45 · Agent, with L1 beside it

> So we turn it round. The agent gets a store that knows providers and nothing about me, and one lead:
> a domain name.

Send the prompt.

#### 6. The loop · 1:45 to 2:15 · Agent and L1, while it works

> This is the loop. The graph's open ends are the to-do list: a domain nobody has read, an app that is
> called and that nobody deploys. The agent picks one and says why. Then code makes the move: every
> read and every check is code. The agent reads the graph and never writes to it. Each move is a line
> in a journal, and the Relate store is rebuilt from it on every move, in seconds.

#### 7. The moves · 2:15 to 2:37 · Agent and L1, as they print

> Move one: the domain, from a DNS read saved today. Cloudflare answers the name, and the record points
> at Vercel. Move two: the saved Vercel read has a project with this name, built from a repository.
> Move three: that repository, read as data, never run. Gemini, Gradium, and behind Gradium, Scaleway
> and Amazon. Then it stops.

They see three moves in the Agent window (`read-zone`, `read-account`, `scan-repo`) and L1 filling in.
In rehearsal the three moves were in the journal 35 seconds after the prompt was sent, so they should
land as you start this beat. **[room]** The moves print a Cloudflare account id, a Vercel team id and a
public DNS target.

**If the third move has not printed by 2:40**, stop waiting. In the Terminal, `Ctrl-R afterflow`, and
say: "This is the same run, recorded at half past four today, rebuilt from its journal with no model."
Then carry on from beat 8, and in beat 10 search for `afterflow.live` instead of `compare`.

#### 8. How do you know? · 2:37 to 3:03 · Terminal · `Ctrl-R trail`

> Ask how it knows about Amazon. The answer is not a chat log: every move is a node, linked to the move
> it followed and to what it found. So it is a path: lead, DNS read, Vercel read, repository, file and
> line, Gradium, Amazon. The last hop is provider knowledge, with its source and date.

They see `Amazon is reached from 1 repository`, the file and line in `par-hack-game`, then `m0` to `m3`
with the reason and the evidence under each.

#### 9. What it remembers · 3:03 to 3:26 · Terminal · `Ctrl-R memory`

> The full store keeps three more kinds of node. Questions: a hundred and six, a hundred and five open.
> Facts: an agent quoted a line from a repository's docs, code checked it against the file, and only
> then did the question close. And searches that found nothing, so nobody repeats them.

They see `106 questions on record: 105 open, 1 closed`, the fact `f1` with its quoted line and "checked
against the file", and `Searched and found nothing … 6 searches`. This is the committed store from the
full scan, not the store the agent just grew; "the full store" says so.

#### 10. Scored against the full scan · 3:26 to 3:36 · Terminal · `Ctrl-R compare`

> Is it any good? The full scan is the answer key. One lead, three moves: thirty of thirty.

They see `From one lead and 3 moves, this store holds 30 of the 30 things the key holds in this scope.`

#### 11. A deeper chain, replayed · 3:36 to 3:55 · Terminal · `Ctrl-R praxanto` · first to drop

> On a constructed example, six invented services, four deep: seventy-nine of eighty-nine, and it names
> what it missed, one service that no file calls. That run was rebuilt just now from its journal, in
> under a second, with no model.

They see `replayed runs/praxanto.jsonl … 5 moves, 5 repositories`, then `79 of the 89`. Both lines print
in 0.6 seconds.

#### 12. Why a graph, and why Relate · 3:55 to 4:15 · Terminal, no command

> Why a graph, and why Relate? What breaks is a path across repositories, and the open questions on it
> are one more pattern in the same Cypher query. Relate is embedded: one committed file. Clone it, and
> every answer reproduces with no keys, no model and no server.

#### 13. What it does not do, and the close · 4:15 to 4:33

> What it does not do yet: it answered no question today. It found the stack and listed what stays
> open, and it reads no web page yet. That is next. One lead in, every step on record, and a list of
> where nobody has looked.

## If you are behind

| When | If the clock says | Do |
|---|---|---|
| Beat 4 ends | Past 1:45 | Send the prompt first, then say beat 5's line over the start of the run. |
| Beat 10 ends | Past 3:35 | Skip beat 11. Add to beat 10: "and seventy-nine of eighty-nine on a deeper, constructed example". |
| Beat 11 ends | Past 4:10 | Cut beat 12 to its last two sentences. |
| Anywhere | Past 4:40 | Go straight to the last sentence of beat 13. |

## The version with no live run

If the stage session has not been proved clear of permission prompts (`DEMO.md`, pre-flight, step 1),
replay the recorded run into the stage store before you start:

```bash
uv run python -m lead replay runs/afterflow.jsonl --store runs/stage.live
```

L1 then already shows the three moves. Beat 5 becomes: "An agent grew this at half past four today from
one lead, a domain name. This is its journal, replayed with no model." Say beats 6 and 7 over L1's list
of moves, and in beat 10 search for `afterflow.live`. The talk ends near 4:30 either way; what changes is
that nothing can stall.

## For a question, not for the talk

- **Which model is the agent?** Claude Code today. The instructions ask only for running commands and
  reading files. Mistral is planned for the final version, and the graph shows where Mistral's own API
  runs: its sub-processor list, read today, names Microsoft and CoreWeave, and Google with the note
  "US API". That is hosting, not control: Mistral AI is a French company, and the map's table says so.
  On the map's "Controlled by" lens the thin line from Mistral ends at "runs on Alphabet Inc.", and the
  panel lists the two it cannot draw, Microsoft and CoreWeave, which have no office on record.
- **Where is Neo4j in this?** The embedded Relate store is the source of truth. A copy of it, without
  packages, was pushed to a hosted Neo4j instance this afternoon for viewing: 841 nodes, 2,319
  relationships. Nobody has looked at the whole of it in the viewer yet, so do not offer to open it.
- **Is the run live?** The choosing is live. The DNS and Vercel data are reads saved today and printed
  with their date. The agent makes no new account read and clones nothing.
- The other likely questions, with answers, are in `DEMO.md` under "Questions likely from the judges".

## Before you walk up

`DEMO.md`'s pre-flight applies as written. Three things are added by this talk:

1. S2 is open and on "Runs in" (press `1` if it is not).
2. The `print -s` block has been pasted, and `Ctrl-R trail` finds the command.
3. The phone page is open on beat 1, and the phone will not lock or ring.
