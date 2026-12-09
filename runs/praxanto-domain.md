# Run 3: Praxanto, from a domain

Wednesday 9 December 2026, finished 15:36 Paris. **Praxanto is a constructed example.** Its domain
`praxanto.example` and its six repositories under `fixtures/reference-stack/` were made up for testing.
The three account reads it folds in are constructed too: they are files under `fixtures/accounts/`
(`cloudflare-praxanto.json`, `vercel-praxanto.json`, `fly-praxanto.json`), and no such accounts exist.
The two public DNS reads it folds in are real reads, saved on 9 December 2026:
`resolve/reads/bedrock-runtime.eu-west-3.amazonaws.com.json` and `resolve/reads/cloud.langfuse.com.json`.
No new read of any kind was made, and nothing in any repository was run.

| | |
|---|---|
| Lead | the domain `praxanto.example` |
| Agent | Claude Code, following `agent/stack-scout/SKILL.md` |
| Store | `runs/praxanto-domain.live/` (git-ignored) |
| Journal | `runs/praxanto-domain.jsonl` (33 lines: 1 lead, 11 moves, 21 questions opened) |
| Budget | 12 moves, leads only; 11 spent |
| Full terminal output | `runs/praxanto-domain.log` |

```bash
uv run python -m lead start host praxanto.example --store runs/praxanto-domain.live --journal runs/praxanto-domain.jsonl
```

`start` loaded provider knowledge only: 33 organisations, 52 services, 0 repositories.

## The moves

| # | Frontier entry chosen | Why that one | Move | What it added |
|---|---|---|---|---|
| m1 | `zone:praxanto.example` | The only entry: the lead names the domain, and a constructed DNS read of the zone is held. | `read-zone` | Folded in the zone from `fixtures/accounts/cloudflare-praxanto.json` (constructed, written 2026-12-09). 1 account (Cloudflare praxanto); 1 zone; 4 hostnames. Graph 138 -> 145 nodes, 123 -> 136 relationships. New: `account:vercel:praxanto`, `account:fly:praxanto`. |
| m2 | `account:vercel:praxanto` | Two account reads, both rule 3. The Vercel read holds two projects behind three hostnames (`praxanto.example`, `www.`, `pro.`), the Fly read one app behind one (`api.`), so Vercel unlocks more. It was also listed first. | `read-account` | Folded in the projects praxanto-clinic and praxanto-patient from `fixtures/accounts/vercel-praxanto.json` (constructed, written 2026-12-09). 1 account (Vercel praxanto); 2 projects. Graph 145 -> 149, 136 -> 143. New: `repo:praxanto-web`. |
| m3 | `repo:praxanto-web` | A repository on the frontier (rule 1). The read says praxanto-clinic is built from `praxanto/praxanto-web` per the project's git link (root directory `apps/clinic`), and a repository of that name is on disk. It outranks the Fly read. | `scan-repo` | Scanned `fixtures/reference-stack/praxanto-web` (a constructed example) as data. 1 repository; 4 services now reached (Clerk, Cloudflare, Fly.io, Vercel); 4 organisations (Clerk, Cloudflare, Fly.io, Vercel); 7 files; open questions 7 -> 10. Graph 149 -> 171, 143 -> 196. New: `app:praxanto-gateway`, q8, q9, q10. |
| m4 | `app:praxanto-gateway` | A called app that no scanned repository deploys (rule 2): `packages/api-client/src/index.ts:2` names `praxanto-gateway.fly.dev`. It was the only such app, and it outranks the Fly read. | `find-app` | Searched the deploy files of 24 repositories on disk; `fixtures/reference-stack/praxanto-gateway/fly.toml:2` declares the Fly app, so it was scanned (a constructed example). 1 repository; 1 call between repositories (praxanto-web -> praxanto-gateway); 6 files. Graph 171 -> 184, 196 -> 224. New: `app:praxanto-assistant`, `app:praxanto-booking`, q11. |
| m5 | `app:praxanto-assistant` | Two called apps (rule 2), with 1 file each (`src/upstreams/assistant.ts:1`, `src/upstreams/booking.ts:1`). A tie the rules do not break, so I took the first as listed. | `find-app` | `fixtures/reference-stack/praxanto-assistant/fly.toml:2` declares the app; scanned it (a constructed example). 1 repository; 4 services now reached (Amazon Bedrock, Langfuse, Langfuse Cloud, Qovery AI gateway); 4 organisations (Amazon, Anthropic, Langfuse, Qovery (BIRDSIGHT SAS)); 1 call (praxanto-gateway -> praxanto-assistant); 6 files; open questions 10 -> 12. Graph 184 -> 198, 224 -> 259. New: `host:bedrock-runtime.eu-west-3.amazonaws.com`, `host:cloud.langfuse.com`, q1, q13, q12. |
| m6 | `app:praxanto-booking` | The only called app left (rule 2). It outranks the account read and the two hostnames. | `find-app` | `fixtures/reference-stack/praxanto-booking/fly.toml:2` declares the app; scanned it (a constructed example). 1 repository; 3 services now reached (Aiven for Apache Kafka, Apache Kafka, Supabase); 2 organisations (Aiven, Supabase, Inc.); 1 call (praxanto-gateway -> praxanto-booking); 5 files; open questions 12 -> 14. Graph 198 -> 211, 259 -> 288. New: `app:praxanto-billing`, q14, q15, q3. |
| m7 | `app:praxanto-billing` | The only called app (rule 2): `app/billing_client.py:5` (env `PRAXANTO_BILLING_URL`). | `find-app` | `fixtures/reference-stack/praxanto-billing/fly.toml:2` declares the app; scanned it (a constructed example). 1 repository; 3 services now reached (Aiven for PostgreSQL, Payflows, PostgreSQL); 1 organisation (Payflows); 1 call (praxanto-booking -> praxanto-billing); 4 files; open questions 14 -> 16. Graph 211 -> 222, 288 -> 313. New: q16, q17. |
| m8 | `account:fly:praxanto` | Three rule-3 entries left: the Fly read and two hostnames. Five reasons rest on the Fly read (the four apps the scans declare, and `api.praxanto.example`), against one file for each hostname, and an account read can name a repository. It was also listed first. | `read-account` | Folded in all of `fixtures/accounts/fly-praxanto.json` (constructed, written 2026-12-09). 1 account (Fly.io praxanto); 5 apps (praxanto-assistant, praxanto-billing, praxanto-booking, praxanto-gateway, praxanto-reminders). Graph 222 -> 229, 313 -> 336. New: `repo:praxanto-reminders`. |
| m9 | `repo:praxanto-reminders` | A repository on the frontier (rule 1). The read says the app praxanto-reminders is built from `praxanto/praxanto-reminders` per its running image, and a repository of that name is on disk. It outranks the hostnames. | `scan-repo` | Scanned `fixtures/reference-stack/praxanto-reminders` (a constructed example) as data. 1 repository; 1 service now reached (Resend); 1 organisation (Resend); 3 files; open questions 16 -> 20. Graph 229 -> 242, 336 -> 363. New: q19, q20, q21, q18. |
| m10 | `host:bedrock-runtime.eu-west-3.amazonaws.com` | Two hostnames left (rule 3), each with 1 file and a saved read. A tie, so I took the first as listed. | `resolve-host` | Folded in the saved read (public DNS over HTTPS, dns.google JSON API, asked with no client subnet, read 2026-12-09). It shows the hostname answers in aws:eu-west-3. 1 public DNS read. Graph 242 -> 244, 363 -> 369. Nothing new on the frontier. |
| m11 | `host:cloud.langfuse.com` | The only entry `lead` could follow. | `resolve-host` | Folded in the saved read (same source, read 2026-12-09). It shows the name goes via `prod-eu-loadbalancer-1283300419.eu-west-1.elb.amazonaws.com`, answers in aws:eu-west-1, and is an alias of AWS. 1 public DNS read. Graph 244 -> 246, 369 -> 376. Nothing new on the frontier. |

After m11 the frontier held 15 questions and nothing `lead` could follow.

## The questions

This run was **leads only**, so no question was worked: no `memory show`, `fact`, `looked` or `says`.
The scans opened 14 questions (q8 to q21). One of them, q9 ("Where does Fly.io run for praxanto-web?"),
was opened by m3 and is stored as "settled by the scan" after m4 found the gateway. Seven came with the
provider knowledge (q1 to q7). At the stop, 20 of the 21 were open:

| Question | Files resting on it |
|---|---|
| q10: Where is Clerk incorporated? | 10 |
| q3: Who holds Aiven Oy's shares? | 7 |
| q8: Where does Clerk run for praxanto-web? | 6 |
| q1: Which AWS region runs the Bedrock models behind the Qovery AI gateway? | 4 |
| q11: Where does Clerk run for praxanto-gateway? | 4 |
| q13: Where does Qovery AI gateway run for praxanto-assistant? | 4 |
| q12: Where does Langfuse Cloud run for praxanto-assistant? | 3 |
| q14: Where does Aiven for Apache Kafka run for praxanto-booking? | 3 |
| q15: Where does Supabase run for praxanto-booking? | 3 |
| q16: Where does Aiven for PostgreSQL run for praxanto-billing? | 3 |
| q17: Where does Payflows run for praxanto-billing? | 3 |
| q19: Where does Resend run for praxanto-reminders? | 2 |
| q20: Where is Resend incorporated? | 2 |
| q21: Who runs what `env SMS_API_URL` points at in praxanto-reminders? | 2 |
| q18: Where does Aiven for Apache Kafka run for praxanto-reminders? | 1 |
| q2, q4, q5, q6, q7 (under `--all`) | 0 |

## Stop

**Leads only, and `lead` can follow nothing:** the frontier said "0 that lead can follow now", and
every entry left on it is a question. 11 of 12 moves were spent.

Where nobody has looked:

- Every lead the frontier offered was followed. None was refused, and none was left unfollowed.
- The Cloudflare read was folded in for the zone `praxanto.example` only, because only it was named.
  The Vercel move folded in the two projects the hostnames lead to; nothing in the graph points at
  anything else in that read. The Fly move folded in all of its read. All three reads are constructed.
- No account read is held for Clerk, Supabase, Aiven, Payflows, Resend, Qovery, Langfuse or Amazon. For
  those the code is the only evidence, plus the two public DNS reads for the Bedrock and Langfuse
  hostnames.
- q21: the scan found `SMS_API_URL` in praxanto-reminders and no evidence of who is behind it. The
  what-if names it as a setting "with nobody evidenced behind, so possibly further paths". Nobody has
  looked.
- The 15 questions in the table above are open, and nobody has looked (the run was leads only). Five
  more that come with the provider knowledge (q2, q4, q5, q6, q7) concern providers that nothing found
  here reaches.
- The find-app moves searched the deploy files of 24 repositories on disk. All six under
  `fixtures/reference-stack/` (constructed examples) were reached. No frontier entry led to the other
  18, and they were not scanned.

## Against the key

```
$ uv run python compare.py runs/praxanto-domain.live --workspace reference-stack --journal runs/praxanto-domain.jsonl

=== What of the key does runs/praxanto-domain.live hold? ===
    key: /Users/alexbeverage/Code/Hackathons/neo4j-hackathon/stack.rl    scope: workspace reference-stack: Praxanto (a constructed example)
    matched by the graph's own keys; tests and spike scripts are included, because this compares what
    the stores hold, not what an answer counts

  repositories                                                     6 of 6  
  repository reaches hosted service                               18 of 18    and 2 the key does not have
      not in the key: praxanto-gateway -> Cloudflare
      not in the key: praxanto-web -> Cloudflare
  hosted services, with those behind them                         14 of 14    and 1 the key does not have
      not in the key: Cloudflare
  hops between services                                            4 of 4  
  organisations behind them                                       12 of 12    and 1 the key does not have
      not in the key: Cloudflare
  calls between repositories                                       4 of 4  
  files that make those calls                                      4 of 4  
  assets                                                          19 of 19 
  assets placed in a region                                        8 of 8  
  account reads                                                    0 of 0     and 3 the key does not have
      not in the key: cloudflare:praxanto
      not in the key: fly:praxanto
      not in the key: vercel:praxanto
  deployments an account shows                                     0 of 0     and 7 the key does not have
      not in the key: fly:praxanto:praxanto-assistant
      not in the key: fly:praxanto:praxanto-billing
      not in the key: fly:praxanto:praxanto-booking
      not in the key: fly:praxanto:praxanto-gateway
      not in the key: fly:praxanto:praxanto-reminders
      not in the key: vercel:praxanto:praxanto-clinic
      not in the key: vercel:praxanto:praxanto-patient
  DNS zones                                                        0 of 0     and 1 the key does not have
      not in the key: praxanto.example
  hostnames                                                        0 of 0     and 4 the key does not have
      not in the key: api.praxanto.example
      not in the key: praxanto.example
      not in the key: pro.praxanto.example
      not in the key: www.praxanto.example
  what an account read puts in front of, or under, a repository    0 of 0     and 6 the key does not have
      not in the key: praxanto-gateway -[FRONTED_BY]-> Cloudflare (api.praxanto.example)
      not in the key: praxanto-web -[FRONTED_BY]-> Cloudflare (praxanto.example)
      not in the key: praxanto-web -[FRONTED_BY]-> Cloudflare (pro.praxanto.example)
      not in the key: praxanto-web -[FRONTED_BY]-> Cloudflare (www.praxanto.example)
      not in the key: praxanto-web -[RUNS_ON]-> Vercel (praxanto-clinic)
      not in the key: praxanto-web -[RUNS_ON]-> Vercel (praxanto-patient)

  every row together                                              89 of 89    and 25 the key does not have

  The agent's store also holds 21 questions (20 open), 0 checked facts and 0 recorded searches that found nothing.
  Its journal, runs/praxanto-domain.jsonl: the lead is host praxanto.example; 11 moves (4 find-app, 2 read-account, 1 read-zone, 2 resolve-host, 2 scan-repo); memory lines: 21 open.
  From one lead and 11 moves, this store holds 89 of the 89 things the key holds in this scope.
```

Each of the 25 rows the key does not have comes from the three constructed account reads, which the
key's workspace does not hold: 3 account reads, 7 deployments, 1 zone, 4 hostnames, 6 links an account
read puts in front of or under a repository, and Cloudflare (2 repository reaches, 1 service, 1
organisation). No scanned file uses Cloudflare (0 files in the store; the query is in the log). The
graph holds it from the DNS records.

## The answer it can now give

All six repositories reach Fly.io, so this is the organisation the question is asked about:

```
$ uv run python queries.py --store runs/praxanto-domain.live --only what-if --org "Fly.io"

=== 2. What if Fly.io went dark: features that reach it, and the chain that explains why ===
    (ownership as of 2026-12-09; fallbacks are not subtracted yet; a documented local alternative is flagged)

  praxanto-booking / (root): Fly.io -> Fly.io
      1 files (medium confidence)
      all of them only through a candidate (documented, not confirmed by the code or an account): .env.example:8 is the only line that names Fly.io; PRAXANTO_BILLING_URL names no provider, and nothing in the code is Fly.io's (no import, no address)
      e.g. app/billing_client.py:5  (env PRAXANTO_BILLING_URL)  because  .env.example:8: The billing service, deployed as praxanto-billing.fly.dev.
  praxanto-gateway / (root): Fly.io -> Fly.io
      2 files (medium confidence)
      all of them only through a candidate (documented, not confirmed by the code or an account): .env.example:1 is the only line that names Fly.io; PRAXANTO_BOOKING_URL names no provider, and nothing in the code is Fly.io's (no import, no address)
      e.g. src/upstreams/assistant.ts:1  (env PRAXANTO_ASSISTANT_URL)  because  .env.example:4: The assistant service, deployed as praxanto-assistant.fly.dev.
  praxanto-web / packages/api-client: Fly.io -> Fly.io
      1 files (high confidence)
      e.g. packages/api-client/src/index.ts:2  (host praxanto-gateway.fly.dev)  because  hostname written in the code
  Distinct files (a file on two chains is counted once): praxanto-booking 1 (1 only through a candidate), praxanto-gateway 2 (2 only through a candidate), praxanto-web 1

  Deployed on it (a deploy config in the repository; whether that deployment is live today is not in the code,
  so where an account has been read, what it showed is on the line below):
      praxanto-assistant: Fly.io -> Fly.io (app: praxanto-assistant); evidence fly.toml
          account, read 2026-12-09: deployed, 1 of 1 machine started, in cdg x1; last release 2026-12-07
      praxanto-billing: Fly.io -> Fly.io (app: praxanto-billing); evidence fly.toml
          account, read 2026-12-09: deployed, 1 of 1 machine started, in fra x1; last release 2026-12-02
      praxanto-booking: Fly.io -> Fly.io (app: praxanto-booking); evidence fly.toml
          account, read 2026-12-09: deployed, 2 of 2 machines started, in cdg x2; last release 2026-12-07
      praxanto-gateway: Fly.io -> Fly.io (app: praxanto-gateway); evidence fly.toml
          account, read 2026-12-09: deployed, 3 of 3 machines started, in fra x1, cdg x2; last release 2026-12-08
      praxanto-reminders: Fly.io -> Fly.io (app: praxanto-reminders); evidence fly.toml
          account, read 2026-12-09: deployed, 1 of 1 machine started, in cdg x1; last release 2026-11-30
  1 setting with nobody evidenced behind, so possibly further paths: q21

  Behind those files, following imports (a file that imports one of them, and so on):
      praxanto-booking: 2 more files, by imports away: 1 at 1, 1 at 2
      praxanto-gateway: 3 more files, by imports away: 2 at 1, 1 at 2
      praxanto-web: 5 more files, by imports away: 3 at 1, 2 at 2

  Across repositories (a file names the address of an app that another repository deploys;
  the call reaches whatever that repository's code reaches, which request needs what is not modelled):
      praxanto-gateway -> praxanto-booking (praxanto-booking): 1 files (medium confidence); 2 more files import them, up to 2 imports away
          e.g. src/upstreams/booking.ts:1  (env PRAXANTO_BOOKING_URL)  because  .env.example:1: The booking service, deployed as praxanto-booking.fly.dev.; praxanto-booking/fly.toml declares the Fly app praxanto-booking
      praxanto-web -> praxanto-gateway (praxanto-gateway): 1 files (high confidence); 5 more files import them, up to 2 imports away
          e.g. packages/api-client/src/index.ts:2  (host praxanto-gateway.fly.dev)  because  praxanto-gateway/fly.toml declares the Fly app praxanto-gateway

  The longest chain, end to end:
      praxanto-web/apps/patient/src/main.tsx  imports
      praxanto-web/apps/patient/src/book.tsx  imports
      praxanto-web/packages/api-client/src/index.ts  calls the app praxanto-gateway  (packages/api-client/src/index.ts:2)
      praxanto-gateway/src/upstreams/booking.ts  calls the app praxanto-booking  (src/upstreams/booking.ts:1)
      praxanto-booking/app/billing_client.py  reaches Fly.io  (app/billing_client.py:5, env PRAXANTO_BILLING_URL)
      Fly.io -> Fly.io
      (from one call to the next the link is the repository the app is deployed from, not a path through its code)
```

## The trail: "how do you know about praxanto-reminders?"

This repository is one that no scanned code calls. It is three moves from the domain, and only the Fly
account read leads to it:

```
$ uv run python -m lead trail praxanto-reminders --store runs/praxanto-domain.live
praxanto-reminders (repository), from the first lead:
  m0  lead          the hostname praxanto.example
  m1  read-zone     praxanto.example  <- m0
      the lead names it; a constructed DNS read of the zone praxanto.example is held (Cloudflare, constructed for the Praxanto example; no such account exists, written 2026-12-09)
      evidence: fixtures/accounts/cloudflare-praxanto.json
  m8  read-account  fly:praxanto  <- m1
      praxanto-gateway declares the Fly.io app praxanto-gateway, and the constructed read of the Fly.io organisation praxanto (constructed for the Praxanto example; no such account exists, written 2026-12-09) lists an app of that name (and 4 more reasons)
      evidence: fixtures/accounts/fly-praxanto.json
      evidence: praxanto-assistant declares the Fly.io app praxanto-assistant, and the same read lists an app of that name
      evidence: praxanto-booking declares the Fly.io app praxanto-booking, and the same read lists an app of that name
      evidence: praxanto-billing declares the Fly.io app praxanto-billing, and the same read lists an app of that name
      evidence: the same read holds the app praxanto-gateway, which lists the name api.praxanto.example; its DNS record points at praxanto-gateway.fly.dev (Fly.io)
  m9  scan-repo     praxanto-reminders (a constructed example)  <- m8
      the Fly.io app praxanto-reminders is built from praxanto/praxanto-reminders, per its running image (constructed read of praxanto, 2026-12-09); a repository of that name is on disk at fixtures/reference-stack/praxanto-reminders
      evidence: account read fly:praxanto, 2026-12-09
```

The graph holds four calls between repositories: praxanto-web -> praxanto-gateway, praxanto-gateway ->
praxanto-assistant, praxanto-gateway -> praxanto-booking and praxanto-booking -> praxanto-billing. None of
them reaches praxanto-reminders.

## Where it did not go as planned

Nothing was refused. Every lead the frontier offered was followed, and the store holds 89 of the 89
things the key holds for the workspace. Five things the plan did not say:

- **praxanto-reminders came only from an account.** Following the calls in the code found four of the
  five Fly apps. The fifth is in the graph only because the Fly read lists it and its running image names
  the repository.
- **Cloudflare is in front of traffic for one hostname only.** The DNS record for `api.praxanto.example`
  is `proxied`. The records for `praxanto.example`, `www.praxanto.example` and `pro.praxanto.example` are
  `dns only`. For those three, "in front" means DNS, not traffic.
- **A DNS read does not close a question.** The read of `cloud.langfuse.com` answers in aws:eu-west-1,
  but q12 ("Where does Langfuse Cloud run for praxanto-assistant?") is still open, because a
  `resolve-host` move folds in a read and records no checked fact. q1 asks about the Bedrock models
  behind the Qovery AI gateway. That is a different route from the direct Bedrock hostname that answers
  in aws:eu-west-3, and q1 stays open too.
- **One question settled itself.** m3 opened q9 ("Where does Fly.io run for praxanto-web?"). After m4
  scanned the gateway, the store marks it "settled by the scan".
- **The gateway runs in two regions.** The Fly read shows praxanto-gateway with machines in fra x1 and
  cdg x2. The other Fly apps each run in one region.

## It replays

```
$ uv run python -m lead replay runs/praxanto-domain.jsonl --store runs/praxanto-domain-replay.live
replayed runs/praxanto-domain.jsonl into runs/praxanto-domain-replay.live: 11 moves, 6 repositories
nodes 246, relationships 376
```

`runs/praxanto-domain.live` also holds 246 nodes and 376 relationships. `compare.py` on the replayed
store prints the same rows: 89 of 89, and 25 the key does not have.
