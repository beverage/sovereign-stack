# Run 1: Praxanto, from one repository

Tuesday 8 December 2026, finished 16:32 Paris. Praxanto is a **constructed example**: six invented
repositories under `fixtures/reference-stack/`. Nothing in them was run.

| | |
|---|---|
| Lead | the repository `praxanto-web` |
| Agent | Claude Code, following `agent/stack-scout/SKILL.md` |
| Store | `runs/praxanto.live/` (git-ignored) |
| Journal | `runs/praxanto.jsonl` (34 lines: 1 lead, 5 moves, 17 questions opened, 11 searches) |
| Budget | 8 moves; 5 spent |
| Full terminal output | `runs/praxanto.log` |

```bash
uv run python -m lead start repo praxanto-web --store runs/praxanto.live --journal runs/praxanto.jsonl
```

`start` loaded provider knowledge only: 33 organisations, 52 services, 0 repositories.

## The moves

| # | Frontier entry chosen | Why that one | Move | What it added |
|---|---|---|---|---|
| m1 | `repo:praxanto-web` | The only entry. Nothing is known about the lead until it is scanned. | `scan-repo` | 1 repository; 3 services now reached (Clerk, Fly.io, Vercel); 7 files; open questions 7 -> 10. Graph 138 -> 160 nodes. New on the frontier: `app:praxanto-gateway` and three questions. |
| m2 | `app:praxanto-gateway` | An app that is called and that no scanned repository deploys hides a whole repository; the questions come after. Evidence: `praxanto-web packages/api-client/src/index.ts:2` (host `praxanto-gateway.fly.dev`). | `find-app` | Searched the deploy files of 24 repositories on disk. Found `fixtures/reference-stack/praxanto-gateway/fly.toml:2`. 1 repository; 1 call (praxanto-web -> praxanto-gateway); 6 files. Graph 160 -> 173. New: `app:praxanto-assistant`, `app:praxanto-booking`, one question. |
| m3 | `app:praxanto-assistant` | Two called apps, one file resting on each: a tie the rules do not break, so the first as listed. Evidence: `praxanto-gateway src/upstreams/assistant.ts:1` (env `PRAXANTO_ASSISTANT_URL`). | `find-app` | Found `praxanto-assistant/fly.toml:2`. 1 repository; 4 services now reached (Amazon Bedrock, Langfuse, Langfuse Cloud, Qovery AI gateway); 4 organisations (Amazon, Anthropic, Langfuse, Qovery (BIRDSIGHT SAS)); 1 call (praxanto-gateway -> praxanto-assistant); 6 files. Graph 173 -> 187. New: three questions. |
| m4 | `app:praxanto-booking` | The only called app left that nobody deploys. Evidence: `praxanto-gateway src/upstreams/booking.ts:1` (env `PRAXANTO_BOOKING_URL`). | `find-app` | Found `praxanto-booking/fly.toml:2`. 1 repository; 3 services now reached (Aiven for Apache Kafka, Apache Kafka, Supabase); 2 organisations (Aiven, Supabase, Inc.); 1 call (praxanto-gateway -> praxanto-booking); 5 files. Graph 187 -> 200. New: `app:praxanto-billing` and three questions. |
| m5 | `app:praxanto-billing` | Again the only called app nobody deploys. Evidence: `praxanto-booking app/billing_client.py:5` (env `PRAXANTO_BILLING_URL`). | `find-app` | Found `praxanto-billing/fly.toml:2`. 1 repository; 3 services now reached (Aiven for PostgreSQL, Payflows, PostgreSQL); 1 organisation (Payflows); 1 call (praxanto-booking -> praxanto-billing); 4 files. Graph 200 -> 211. New: two questions. |

After m5 the frontier held 11 questions and nothing `lead` could follow.

## The questions

Worked in the order the frontier gave, by how many files rest on each. Each repository was searched as
data (README, `.env.example`, deploy config, the files that name the service). **No line in the five
repositories states an answer to any of them**, so every one is a recorded search and none is a fact.

| Search | Question | Files resting on it | Where searched | What was found instead |
|---|---|---|---|---|
| l1 | q10: Where is Clerk incorporated? | 10 | praxanto-web, praxanto-gateway | Clerk is named only as a key and an SDK import. The answer would be on a page outside the repositories; this run read no page. |
| l2 | q3: Who holds Aiven Oy's shares? | 6 | praxanto-booking, praxanto-billing | Aiven is named twice, as a provider. Not something a repository states; no page was read. |
| l3 | q8: Where does Clerk run for praxanto-web? | 6 | praxanto-web | The only region is `cdg1` in the two `vercel.json` files; it places the Vercel deployment, not Clerk. |
| l4 | q1: Which AWS region runs the Bedrock models behind the Qovery AI gateway? | 4 | praxanto-assistant | `app/bedrock_route.py:5` names `eu-west-3`, for the **direct** route to Bedrock. That is another path, so it was not recorded as the answer. |
| l5 | q11: Where does Clerk run for praxanto-gateway? | 4 | praxanto-gateway | Only `cdg` in `fly.toml:3`, the gateway's own app. |
| l6 | q13: Where does Qovery AI gateway run for praxanto-assistant? | 4 | praxanto-assistant | Only the app's own `cdg` and the direct route's `eu-west-3`. |
| l7 | q12: Where does Langfuse Cloud run for praxanto-assistant? | 3 | praxanto-assistant | `app/tracing.py:6` sets `https://cloud.langfuse.com`: the service, no region. |
| l8 | q14: Where does Aiven for Apache Kafka run for praxanto-booking? | 3 | praxanto-booking | `.env.example:5` names it; the address is left empty. |
| l9 | q15: Where does Supabase run for praxanto-booking? | 3 | praxanto-booking | `.env.example:1` names the project; `SUPABASE_URL` is left empty. |
| l10 | q16: Where does Aiven for PostgreSQL run for praxanto-billing? | 3 | praxanto-billing | `.env.example:6` names it; `DATABASE_URL` is left empty. |
| l11 | q17: Where does Payflows run for praxanto-billing? | 3 | praxanto-billing | `.env.example:1` names it; `PAYFLOWS_API_URL` is left empty. |

One slip, recorded because this file is the fallback: the first attempt at l1 to l4 failed in the
shell before `memory` was started (a quoting mistake in the wrapper, not in the command). Nothing was
written; the four commands were then run again as shown in the log.

## Stop

**The frontier holds nothing left to follow:** no repository, app, domain or account, and eleven
questions that have each been searched once. 5 of 8 moves were spent.

Where nobody has looked:

- **`praxanto-reminders` was never reached.** No file in the five scanned repositories names its app,
  so it never came onto the frontier. Nobody calls it; the run did not go looking for it another way.
- No account was read for this stack: none is held. For Amazon Bedrock, the Qovery AI gateway, Payflows
  and Supabase the code is the only evidence.
- Eleven questions are still open after one search each, and q10, q3 would need a page outside the
  repositories. Five more questions that come with the provider table (q2, q4 to q7) concern providers
  nothing found here reaches; nobody has looked at them in this run.

## Against the key

```
$ uv run python compare.py runs/praxanto.live --workspace reference-stack --journal runs/praxanto.jsonl

  repositories                                                     5 of 6
      missing: praxanto-reminders
  repository reaches hosted service                               15 of 18
      missing: praxanto-reminders -> Aiven for Apache Kafka
      missing: praxanto-reminders -> Fly.io
      missing: praxanto-reminders -> Resend
  hosted services, with those behind them                         13 of 14
      missing: Resend
  hops between services                                            4 of 4
  organisations behind them                                       11 of 12
      missing: Resend
  calls between repositories                                       4 of 4
  files that make those calls                                      4 of 4
  assets                                                          16 of 19
      missing: praxanto-reminders:Aiven for Apache Kafka::-
      missing: praxanto-reminders:Fly.io:praxanto-reminders:cdg
      missing: praxanto-reminders:Resend::-
  assets placed in a region                                        7 of 8
      missing: praxanto-reminders:Fly.io:praxanto-reminders:cdg in fly:cdg
  account reads                                                    0 of 0
  deployments an account shows                                     0 of 0
  DNS zones                                                        0 of 0
  hostnames                                                        0 of 0
  what an account read puts in front of, or under, a repository    0 of 0

  every row together                                              79 of 89

  The agent's store also holds 17 questions (16 open), 0 checked facts and 11 recorded searches that found nothing.
  Its journal, runs/praxanto.jsonl: the lead is repo praxanto-web; 5 moves (4 find-app, 1 scan-repo); memory lines: 11 look, 17 open.
  From one lead and 5 moves, this store holds 79 of the 89 things the key holds in this scope.
```

Every one of the ten missing things is `praxanto-reminders` or follows from it. Nothing in the store is
absent from the key.

## The answer it can now give

`uv run python queries.py --store runs/praxanto.live --only what-if --org "Amazon"` prints four chains
(praxanto-assistant twice, praxanto-billing, praxanto-booking; 4 distinct files) and ends:

```
  The longest chain, end to end:
      praxanto-web/apps/patient/src/main.tsx  imports
      praxanto-web/apps/patient/src/book.tsx  imports
      praxanto-web/packages/api-client/src/index.ts  calls the app praxanto-gateway  (packages/api-client/src/index.ts:2)
      praxanto-gateway/src/upstreams/booking.ts  calls the app praxanto-booking  (src/upstreams/booking.ts:1)
      praxanto-booking/app/billing_client.py  calls the app praxanto-billing  (app/billing_client.py:5)
      praxanto-billing/app/payflows.py  reaches Payflows  (app/payflows.py:7, env PAYFLOWS_CLIENT_SECRET)
      Payflows -> Amazon Cognito -> Amazon
```

It lists q1, q13, q15 and q17 as not evidenced on the answer's path, each marked "searched 1x, nothing found".

## The trail: "how do you know about Amazon?"

```
$ uv run python -m lead trail "Amazon" --store runs/praxanto.live
Amazon is reached from 3 repositories:
  praxanto-assistant: app/bedrock_route.py:12 (env AWS_BEARER_TOKEN_BEDROCK)  (and 3 more)
  praxanto-billing: app/payflows.py:7 (env PAYFLOWS_CLIENT_SECRET) uses Payflows, which leads on to Amazon Cognito  (and 2 more)
  praxanto-booking: app/store.py:5 (env SUPABASE_URL) uses Supabase, which leads on to AWS  (and 2 more)
found by these moves, from the first lead:
  m0  lead          the repository praxanto-web
  m1  scan-repo     praxanto-web (a constructed example)  <- m0
      the lead names it; on disk at fixtures/reference-stack/praxanto-web (a constructed example)
  m2  find-app      praxanto-gateway (a constructed example)  <- m1
      praxanto-web names praxanto-gateway.fly.dev and no scanned repository deploys that app (1 file)
      evidence: praxanto-web packages/api-client/src/index.ts:2 (host praxanto-gateway.fly.dev)
      evidence: fixtures/reference-stack/praxanto-gateway/fly.toml:2 declares the Fly app praxanto-gateway
  m3  find-app      praxanto-assistant (a constructed example)  <- m2
      praxanto-gateway names praxanto-assistant.fly.dev and no scanned repository deploys that app (1 file)
      evidence: praxanto-gateway src/upstreams/assistant.ts:1 (env PRAXANTO_ASSISTANT_URL)
      evidence: fixtures/reference-stack/praxanto-assistant/fly.toml:2 declares the Fly app praxanto-assistant
  m4  find-app      praxanto-booking (a constructed example)  <- m2
      praxanto-gateway names praxanto-booking.fly.dev and no scanned repository deploys that app (1 file)
      evidence: praxanto-gateway src/upstreams/booking.ts:1 (env PRAXANTO_BOOKING_URL)
      evidence: fixtures/reference-stack/praxanto-booking/fly.toml:2 declares the Fly app praxanto-booking
  m5  find-app      praxanto-billing (a constructed example)  <- m4
      praxanto-booking names praxanto-billing.fly.dev and no scanned repository deploys that app (1 file)
      evidence: praxanto-booking app/billing_client.py:5 (env PRAXANTO_BILLING_URL)
      evidence: fixtures/reference-stack/praxanto-billing/fly.toml:2 declares the Fly app praxanto-billing
```

## Where it did not go as planned

- **Five repositories of six.** The plan expected gateway, booking, billing; the run also found
  praxanto-assistant (the gateway calls it) and could not find praxanto-reminders (nobody calls it).
- **The order was web, gateway, assistant, booking, billing.** Assistant came before booking on a tie
  the rules do not break. The chain to Payflows is the same either way.
- **No checked fact.** The fixture repositories state no region for any service the questions ask
  about, so all eleven are searches. The fact checker was therefore not exercised on a constructed
  repository in this run.

## It replays

```
$ uv run python -m lead replay runs/praxanto.jsonl --store runs/praxanto-replay.live
replayed runs/praxanto.jsonl into runs/praxanto-replay.live: 5 moves, 5 repositories
nodes 222, relationships 293
```

`runs/praxanto.live` also holds 222 nodes and 293 relationships, and `compare.py` on the replayed store
prints the same rows: 79 of 89.
