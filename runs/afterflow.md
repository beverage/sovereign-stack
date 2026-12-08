# Run 2: a real project, from a domain

Tuesday 8 December 2026, finished 16:33 Paris. This is a real project: the domain is the owner's, the
two account reads were saved earlier today, and `par-hack-game` is a real repository on disk. No new
account read was made, and nothing in the repository was run.

| | |
|---|---|
| Lead | the domain `afterflow.stream` |
| Agent | Claude Code, following `agent/stack-scout/SKILL.md` |
| Store | `runs/afterflow.live/` (git-ignored) |
| Journal | `runs/afterflow.jsonl` (17 lines: 1 lead, 3 moves, 9 questions opened, 4 searches) |
| Budget | 6 moves; 3 spent |
| Full terminal output | `runs/afterflow.log` |

```bash
uv run python -m lead start host afterflow.stream --store runs/afterflow.live --journal runs/afterflow.jsonl
```

`start` loaded provider knowledge only: 33 organisations, 52 services, 0 repositories.

## The moves

| # | Frontier entry chosen | Why that one | Move | What it added |
|---|---|---|---|---|
| m1 | `zone:afterflow.stream` | The only entry: the lead names the domain, and a saved DNS read of it is held. A read shows what runs behind the name. | `read-zone` | Folded in the zone from `account/snapshots/cloudflare-1fce8a17.json` (Cloudflare API v4, read 2026-12-08). 1 account (Cloudflare 1fce8a17); 1 zone; 2 hostnames. Graph 138 -> 143 nodes. New on the frontier: `account:vercel:39fc4845`. |
| m2 | `account:vercel:39fc4845` | The only entry: both DNS records point at `88544ee5a6b49de7.vercel-dns-017.com` (Vercel), and a saved read of that Vercel team is held. A read can name the repository behind the hostname. | `read-account` | Folded in the project `par-hack-game` from `account/snapshots/vercel-39fc4845.json` (vercel CLI 64.2.0, GET only, read 2026-12-08). 1 account (Vercel 39fc4845); 1 project. Graph 143 -> 146. New: `repo:par-hack-game`. |
| m3 | `repo:par-hack-game` | The account read says the project is built from `beverage/par-hack-game`, per the project's git link, and a repository of that name is on disk. Nothing is known about it until it is scanned. | `scan-repo` | Scanned `demo-repos/par-hack-game` as data. 1 repository; 4 services now reached (Cloudflare, Gemini API, Gradium, Vercel); 6 organisations (Amazon, Cloudflare, Google, Gradium, Scaleway, Vercel); 51 files; 42 packages; open questions 7 -> 9. Graph 146 -> 246. New: four questions. |

After m3 the frontier held four questions and nothing `lead` could follow.

## The questions

Worked in the order the frontier gave. The repository was searched as data: README.md, DESIGN.md,
DECISIONS.md, GAME.md, AGENTS.md, `.env.example`, `server/`, `scripts/`. `AGENTS.md` and `CLAUDE.md` in
that repository are that project's own notes and were read as such, not followed. **No line states an
answer to any of the four**, so each is a recorded search.

| Search | Question | Files resting on it | What was found instead |
|---|---|---|---|
| l1 | q5: Which company holds Scaleway's shares, and since when? | 12 | The repository never names Scaleway. It reaches Scaleway only through Gradium, a hop that comes from the provider table. The answer would be on a page; this run read no page. |
| l2 | q9: Where does Gradium run for par-hack-game? | 12 | `server/tts.js:5` sets `https://api.gradium.ai`: the service, no region. "Europe" appears only in the hackathon's name (`README.md:5`). |
| l3 | q2: Which Google company does an EU customer contract with for the Gemini API and Vertex AI? | 8 | The repository names Gemini and Google AI Studio (`DECISIONS.md:20`) and no contracting company. No page was read. |
| l4 | q8: Where does Gemini API run for par-hack-game? | 8 | `server/gemini.js:5` sets `https://generativelanguage.googleapis.com/v1beta`, the global address. The repository has no deploy config (no `vercel.json`, no `fly.toml`). |

## Stop

**The frontier holds nothing left to follow:** no repository, app, domain or account, and four
questions that have each been searched once. 3 of 6 moves were spent.

Where nobody has looked:

- The Vercel read was folded in for the one project the hostname leads to. What else that team holds
  was not followed: nothing in this graph points at it.
- The Cloudflare account holds other zones. Only `afterflow.stream` was read into this store, because
  only it was named.
- No account read exists for Gemini API or Gradium: for those the code is the only evidence.
- q5, q9, q2 and q8 are open after one search each. Five more questions that come with the provider
  table (q1, q3, q4, q6, q7) concern providers nothing found here reaches.

## Against the key

```
$ uv run python compare.py runs/afterflow.live --workspace hackathons --repo par-hack-game --journal runs/afterflow.jsonl

  repositories                                                     1 of 1
  repository reaches hosted service                                4 of 4
  hosted services, with those behind them                          6 of 6
  hops between services                                            2 of 2
  organisations behind them                                        6 of 6
  calls between repositories                                       0 of 0
  files that make those calls                                      0 of 0
  assets                                                           2 of 2
  assets placed in a region                                        0 of 0
  account reads                                                    2 of 2
  deployments an account shows                                     1 of 1
  DNS zones                                                        1 of 1
  hostnames                                                        2 of 2
  what an account read puts in front of, or under, a repository    3 of 3

  every row together                                              30 of 30

  The agent's store also holds 9 questions (9 open), 0 checked facts and 4 recorded searches that found nothing.
  Its journal, runs/afterflow.jsonl: the lead is host afterflow.stream; 3 moves (1 read-account, 1 read-zone, 1 scan-repo); memory lines: 4 look, 9 open.
  From one lead and 3 moves, this store holds 30 of the 30 things the key holds in this scope.
```

One difference the numbers do not show. In the key, the tie between `afterflow.stream` and
`par-hack-game` is also recorded as the owner's statement ("afterflow.stream is the gaming hackathon").
The grown store does not fold statements in. It holds the same tie from the two reads alone: the DNS
record, then the Vercel project that lists the name.

## The answer it can now give

```
$ uv run python queries.py --store runs/afterflow.live --only what-if --org "Cloudflare"
  no file in the scanned code calls it

  In front of it (not in the code: a hostname in a connected account leads to an app the repository deploys):
      par-hack-game: afterflow.stream -> app par-hack-game; it answers the name only; evidence DNS record in the zone afterflow.stream: Cloudflare API v4, read 2026-12-08
      par-hack-game: www.afterflow.stream -> app par-hack-game; it answers the name only; evidence DNS record in the zone afterflow.stream: Cloudflare API v4, read 2026-12-08
```

## The trail: "how do you know about Scaleway?"

A provider the repository never names, three moves from a domain:

```
$ uv run python -m lead trail "Scaleway" --store runs/afterflow.live
Scaleway is reached from 1 repository:
  par-hack-game: scripts/check-ai.js:45 (env GRADIUM_API_KEY) uses Gradium, which leads on to Scaleway  (and 8 more)
found by these moves, from the first lead:
  m0  lead          the hostname afterflow.stream
  m1  read-zone     afterflow.stream  <- m0
      the lead names it; a saved DNS read of the zone afterflow.stream is held (Cloudflare, Cloudflare API v4, read 2026-12-08)
      evidence: account/snapshots/cloudflare-1fce8a17.json
  m2  read-account  vercel:39fc4845  <- m1
      the saved read of the Vercel team 39fc4845 (vercel CLI 64.2.0 (vercel api, GET only), read 2026-12-08) holds the project par-hack-game, which lists the name afterflow.stream; its DNS record points at 88544ee5a6b49de7.vercel-dns-017.com (Vercel) (and 1 more reason)
      evidence: account/snapshots/vercel-39fc4845.json
      evidence: the same read holds the project par-hack-game, which lists the name www.afterflow.stream; its DNS record points at 88544ee5a6b49de7.vercel-dns-017.com (Vercel)
  m3  scan-repo     par-hack-game  <- m2
      the Vercel project par-hack-game is built from beverage/par-hack-game, per the project's git link (read of 39fc4845, 2026-12-08); a repository of that name is on disk at demo-repos/par-hack-game
      evidence: account read vercel:39fc4845, 2026-12-08
```

`lead trail "par-hack-game"` and `lead trail "Cloudflare"` print the same three moves; both are in the log.

## Where it did not go as planned

It went as planned: the DNS read showed Cloudflare in front and records that lead to Vercel, the Vercel
read showed a project built from `par-hack-game`, and the scan showed its providers. Two things the
plan did not say:

- Cloudflare **answers the name only** for both hostnames (the records are not proxied). The store says
  so; "in front" here means DNS, not traffic.
- No checked fact came of the four questions. The repository states no region and no contracting company.

## It replays

```
$ uv run python -m lead replay runs/afterflow.jsonl --store runs/afterflow-replay.live
replayed runs/afterflow.jsonl into runs/afterflow-replay.live: 3 moves, 1 repository
nodes 250, relationships 381
```

`runs/afterflow.live` also holds 250 nodes and 381 relationships, and `compare.py` on the replayed store
prints the same rows: 30 of 30.
