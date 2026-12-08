# The five-minute talk: the problem, then the tech

Tuesday 8 December 2026. Written for a slot of up to five minutes. At about 150 words a minute it ends
at **4:54**, which leaves 6 seconds. The first 1:29 is the problem; the rest is how it works.

[`DEMO.md`](DEMO.md) still holds the pre-flight, the fallbacks, the measured timings and the table of
figures. This file changes the order and the words, not the commands. Every figure below was read again
against the committed store and the recorded runs while this was written.

If you read nothing else:

1. **Problem first, for a minute and a half.** Two pages of your own repository, no agent yet. End on
   "nobody has looked": that sentence is what makes the agent necessary.
2. **The live run is the deep dive.** It takes 65 seconds, and what you say over it is the architecture.
   Then you ask Claude the question the talk opened with, and four terminal answers follow: how it
   knows, what it remembers, how it scores, how it replays.
3. **Six seconds is not much.** If the clock is past 4:11 when beat 11 ends, skip beat 12 (the
   replay) and say its numbers in one breath. That gives back 15 seconds.

## Why this order

The four criteria are each scored 1 to 5. Three score the agent and its graph memory; one scores
real-world impact. The problem section is the only place the fourth is earned, and it is also what makes
the agent's to-do list make sense.

| Criterion | Where it is earned |
|---|---|
| Real-world impact and potential | Beats 1 to 4, and beat 8, where the agent's own store answers the same question |
| Functionality and prototype | Beats 5 to 7 (live), 8 (the answer), 11 and 12 (scored, replayed) |
| Innovation and graph integration | Beats 9 and 10: moves, questions, facts and dead ends as nodes |
| Theme: graph-powered agents | Beat 6: the graph's open ends are the agent's context and its to-do list. Beat 8: you ask it, and it answers from the graph it grew |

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
| **Agent** | A fresh Claude Code session in the repository, prompt pasted and not sent | Beats 5 to 8 |
| **L1** | `http://127.0.0.1:8765/blast.html`, beside the Agent window | Beats 5 to 7 |
| **Terminal** | A shell in the repository | Beats 9 to 12 |

The prompt, pasted into the Agent window:

```
Follow agent/stack-scout/SKILL.md. The lead is the domain afterflow.stream. Your budget is six moves. Build the store in runs/stage.live with the journal runs/stage.jsonl. Before each move, say which frontier entry you chose and why. When you stop, say where nobody has looked. Leads only: leave the questions open.
```

The question for beat 8. Copy it once the prompt is pasted, so that it is the next thing you paste:

```
What breaks if Amazon goes dark? Under forty words.
```

### The terminal commands, one search away

Paste this block into the Terminal once, before you start. It puts seven commands into the shell's history
without running them, so on stage each one is `Ctrl-R`, a word, `Enter`. The order matters: it is what
makes each word find the right command.

```bash
print -s 'uv run python -m lead replay runs/praxanto.jsonl --store runs/praxanto-replay.live && uv run python compare.py runs/praxanto-replay.live --workspace reference-stack --journal runs/praxanto.jsonl | tail -2'
print -s 'uv run python compare.py runs/afterflow.live --workspace hackathons --repo par-hack-game --journal runs/afterflow.jsonl | tail -2'
print -s 'uv run python -m lead replay runs/afterflow.jsonl --store runs/stage.live'
print -s 'uv run python queries.py --store runs/stage.live --only what-if --org "Amazon"'
print -s 'uv run python -m lead trail "Amazon" --store runs/stage.live'
print -s 'uv run python queries.py --only memory | head -12'
print -s 'uv run python compare.py runs/stage.live --workspace hackathons --repo par-hack-game --journal runs/stage.jsonl | tail -2'
```

| Beat | Search for | Finds |
|---|---|---|
| 9 | `trail` | The trail behind Amazon, in the store the agent grew |
| 10 | `memory` | What the committed store remembers |
| 11 | `compare` | The agent's store against the full scan |
| 12 | `praxanto` | The Praxanto run replayed, then scored |
| Fallback, beat 8 | `what-if` | What breaks if Amazon goes dark, from the same store, with no agent |
| Fallback, beat 7 | `afterflow` | The recorded run replayed into the stage store |
| Fallback, beat 11 | `afterflow.live` | The recorded run against the full scan |

`print -s` was checked in a bare zsh, not in your stage terminal, and `Ctrl-R` behaves differently if a
fuzzy finder has taken it over. After pasting, try `Ctrl-R trail` once and press `Ctrl-C` to leave it. If
it does not find the command, paste each one from this file instead.

## The talk

Clock times assume about 150 words a minute and three seconds for each click, key or command.

### Part one: the problem · 0:00 to 1:29

#### 1. The question · 0:00 to 0:17 · S1 already on screen

> We all build on other companies' services, and plenty of them we never chose. Here's a question I
> couldn't answer about my own product. If one of them wasn't available tomorrow, what breaks, how
> deep does it go, and who controls it?

#### 2. Your dependency list will not tell you · 0:17 to 0:44 · S1

> Your dependency list won't tell you. This is one of my hackathon repos. Ten files reach Amazon, four
> different ways. Only one is an import. The other three go through something else: Supabase, Gradium,
> and an AI gateway.

Click the bar **Qovery AI gateway**.

> Each hop shows its file and line. The question marks are where we don't have evidence. There are
> four on this one path.

They see: `10 files reach it · 68 more behind them, through imports · 4 open questions on the path`, then
the panel for the gateway with `q38` and `q76` under "Not evidenced". **[room]** The evidence lines show
setting names from the repository's `.env.example`; names only.

#### 3. Three questions, three answers · 0:44 to 1:14 · S2

Switch to S2. It opens on "Runs in".

> And "where is it" is three questions: where it runs, who you sign with, and who controls it. This
> code names one region, Paris. The other six don't name one, and we don't guess.

Press `3`.

> For control, we go by where the parent company is incorporated: two in the EU, five outside. That's
> the lens on screen, not a verdict.

They see, on "Runs in": `1 run in the EU · 0 run outside the EU · 6 no region in the code`, one pin on
Paris. On "Controlled by": `2 parent incorporated in the EU · 5 parent incorporated outside the EU · 0
incorporation not stated`, with lines from Paris to Seattle and Singapore.

#### 4. Nobody has looked · 1:14 to 1:29 · S2

> For most of this, nobody has looked. A spreadsheet doesn't have a place for that. In the graph it's
> a node, an open question on the path it affects. And that list is what the agent works from.

### Part two: how it works · 1:29 to 4:54

#### 5. One lead · 1:29 to 1:46 · Agent, with L1 beside it

> So we flipped it around. The agent starts with a graph that knows providers and nothing about me,
> plus one lead. That could be a repo. Today it's a domain name, the richest start we found.

Send the prompt.

#### 6. The loop · 1:46 to 2:15 · Agent and L1, while it works

> Here's the loop. The to-do list is whatever the graph doesn't know yet: a domain nobody has read, an
> app that gets called but nobody deploys. The agent picks one and says why. Code does the rest, every
> read and every check. The agent reads the graph and never writes to it. Each move is a line in a
> journal, and we rebuild the Relate store from it every move, in seconds.

#### 7. The moves · 2:15 to 2:38 · Agent and L1, as they print

> Move one is the domain. A DNS read we saved today shows Cloudflare answering and the record pointing
> at Vercel. Move two, the saved Vercel read has that project, built from a repo. Move three is the
> repo, read as data and never run. It finds Gemini and Gradium, and behind Gradium, Scaleway and
> Amazon. Then it stops.

They see three moves in the Agent window (`read-zone`, `read-account`, `scan-repo`) and L1 filling in.
In rehearsal the three moves were in the journal 35 seconds after the prompt was sent, so they should
land as you start this beat. **[room]** The moves print a Cloudflare account id, a Vercel team id and a
public DNS target.

**If the third move has not printed by 2:41**, stop waiting. In the Terminal, `Ctrl-R afterflow`, and
say: "This is the same run. We recorded it at half past four today, and I just rebuilt it from its
journal, with no model."
Then carry on from beat 8, but in the Terminal: `Ctrl-R what-if` instead of asking an agent that is
still busy. In beat 11 search for `afterflow.live` instead of `compare`.

#### 8. Ask it the question · 2:38 to 3:06 · Agent · paste the question

> So I'll ask it the question we started with.

In the Agent window, paste the question and press `Enter`. Do not wait: say the next line while it works.

> This is why it's a graph. What breaks is a path across repos, and the open questions on it are one
> more pattern in the same Cypher query.

When the answer is on screen:

> Seven files reach Amazon through Gradium, with two questions still open.

They see the agent run the standard query against the store it grew, then answer in a sentence or two:
`par-hack-game`, 7 files, `Gradium -> AWS -> Amazon`, and the open questions `q1` and `q9`. This is the
question from beat 1, asked of a store that held no repository three moves ago. Read the number of files
off the screen, because the stage run has not been made yet. **[room]** The query's output shows one
setting name from the repository's `.env.example`; a name only.

The clock allows five seconds of waiting. A stand-in agent was asked this twice in rehearsal, against the
recorded run's store, and answered correctly both times. Asked for "three lines at most" from a cold
start, it took 25 seconds: it read its instructions, ran three commands and wrote a long answer. Asked
for "under forty words", it ran the one query and answered in about forty words; that second answer was
not timed, and neither rehearsal was the stage session. **If the answer is not there five seconds after you finish the
"why a graph" line**, go to the Terminal and `Ctrl-R what-if`: the same answer from the same store in
0.2 seconds, with no agent.

#### 9. How do you know? · 3:06 to 3:31 · Terminal · `Ctrl-R trail`

> Next is how it knows about Amazon. That's in the graph too: every move is a node, linked to the move
> before it and to what it found. So the answer is a path: lead, DNS read, Vercel read, repo, file and
> line, Gradium, Amazon. The last hop is provider knowledge, with a source and a date.

They see `Amazon is reached from 1 repository`, the file and line in `par-hack-game`, then `m0` to `m3`
with the reason and the evidence under each.

#### 10. What it remembers · 3:31 to 3:56 · Terminal · `Ctrl-R memory`

> Our full graph keeps three more kinds of node. A hundred and six questions, a hundred and five of
> them still open. Facts, where an agent quoted a line from a repo's docs and code checked it against
> the file before the question closed. And searches that found nothing, so nobody repeats them.

They see `106 questions on record: 105 open, 1 closed`, the fact `f1` with its quoted line and "checked
against the file", and `Searched and found nothing … 6 searches`. This is the committed store from the
full scan, not the store the agent just grew; "our full graph" says so.

#### 11. Scored against the full scan · 3:56 to 4:08 · Terminal · `Ctrl-R compare`

> We check it against our full scan of the same repo. From one lead and three moves, it got thirty out
> of thirty.

They see `From one lead and 3 moves, this store holds 30 of the 30 things the key holds in this scope.`

#### 12. A deeper chain, replayed · 4:08 to 4:27 · Terminal · `Ctrl-R praxanto` · first to drop

> On a constructed example, six invented services, four deep, it got seventy-nine of eighty-nine, and
> it tells you what it missed: one service no file calls. I just rebuilt that run from its journal in
> under a second, with no model.

They see `replayed runs/praxanto.jsonl … 5 moves, 5 repositories`, then `79 of the 89`. Both lines print
in 0.6 seconds.

#### 13. Why Relate · 4:27 to 4:38 · Terminal, no command

> We used Relate because it's embedded: the graph is one file in the repo. Clone it and every answer
> reproduces, with no keys, no model and no server.

#### 14. What it does not do, and the close · 4:38 to 4:54

> Here's what it doesn't do yet. It didn't close any open question today, and it can't read web pages.
> That's next. You give it one lead, it keeps every step on record, and it tells you where nobody has
> looked.

## If you are behind

| When | If the clock says | Do |
|---|---|---|
| Beat 4 ends | Past 1:41 | Send the prompt first, then say beat 5's line over the start of the run. |
| Beat 8, after the "why a graph" line | No answer within five seconds | Terminal, `Ctrl-R what-if`. Say the last line of beat 8 over that. |
| Beat 11 ends | Past 4:11 | Skip beat 12. Add to beat 11: "and seventy-nine of eighty-nine on a deeper, constructed example". It saves 15 seconds. |
| Beat 12 ends | Past 4:32 | Skip beat 13. It saves 11 seconds. |
| Anywhere | Past 4:54 | Go straight to the last sentence of beat 14. |

## The version with no live run

If the stage session has not been proved clear of permission prompts (`DEMO.md`, pre-flight, step 1),
replay the recorded run into the stage store before you start:

```bash
uv run python -m lead replay runs/afterflow.jsonl --store runs/stage.live
```

L1 then already shows the three moves. Beat 5 becomes: "An agent built this at half past four today from
one lead, a domain name. I replayed its journal here, with no model." Say beats 6 and 7 over L1's list
of moves, and in beat 11 search for `afterflow.live`. The Agent window has grown nothing in this version,
so in beat 8 its session must be told where the store is. Paste this instead, and expect about 25
seconds, because it reads its instructions first:

```
Follow agent/stack-scout/SKILL.md. The store is runs/stage.live and the run is finished: make no move. What breaks if Amazon goes dark? Under forty words.
```

That wait takes the talk past five minutes unless you skip beat 12. If you would rather not wait, use
`Ctrl-R what-if` in the Terminal for beat 8.

## For a question, not for the talk

- **Which model is the agent?** Claude Code today. The instructions ask only for running commands and
  reading files. Mistral is planned for the final version, and the graph shows where Mistral's own API
  runs: its sub-processor list, read today, names Microsoft and CoreWeave, and Google with the note
  "US API". That is hosting, not control: Mistral AI is a French company, and the map's table says so.
  On the map's "Controlled by" lens the thin line from Mistral ends at "runs on Alphabet Inc.", and the
  panel lists the two it cannot draw, Microsoft and CoreWeave, which have no office on record.
- **Could it start from something else?** Yes. The start command takes a repository or a hostname
  today, and one recorded run starts from each. Once it is running the agent also follows called apps,
  DNS zones and account reads, but none of those can be the first lead yet. The domain was the richest
  start we found: one saved DNS read led to the host, the Vercel project and the repository.
- **Where is Neo4j in this?** The embedded Relate store is the source of truth. A copy of it, without
  packages, was pushed to a hosted Neo4j instance this afternoon for viewing: 841 nodes, 2,319
  relationships. Nobody has looked at the whole of it in the viewer yet, so do not offer to open it.
- **Is the run live?** The choosing is live. The DNS and Vercel data are reads saved today and printed
  with their date. The agent makes no new account read and clones nothing.
- The other likely questions, with answers, are in `DEMO.md` under "Questions likely from the judges".

## Before you walk up

`DEMO.md`'s pre-flight applies as written. Five things are added by this talk:

1. S2 is open and on "Runs in" (press `1` if it is not).
2. The `print -s` block has been pasted, and `Ctrl-R trail` finds the command.
3. The phone page is open on beat 1, and the phone will not lock or ring.
4. The stage session may run `uv run python queries.py` without asking. `DEMO.md` lists `lead`, `memory`
   and `relate query` to allow; the answer in beat 8 needs this fourth one, or the agent stops at a
   permission prompt in front of the room. Only you can allow it. Ask the beat 8 question once in the
   real window to find out, then delete the stage files again.
5. The beat 8 question is on the clipboard.
