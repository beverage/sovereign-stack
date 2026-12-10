# Praxanto: spec

**A constructed example.** Praxanto is an invented company: no such company, product or deployment
exists (one web search on 8 December 2026 found nothing under that name). It is written only so the
sovereign-stack demo has a topology deeper than a star. No comparison figure may be taken from it.

**The company.** Praxanto, in Lyon, sells online appointment booking to medical practices in France
and Germany. Patients book and pay on a website; practices manage their calendar in a staff console.

Status: approved by Alex and built on 8 December 2026. The expected answers below were checked against a
throwaway store and match. Nothing here is in `stack.rl` yet.

## Repositories

All six live in `fixtures/reference-stack/<name>/`. Providers are seed rows. The first build added nothing to
`seed/providers.toml`; Matomo Cloud and Exoscale, added on 10 December 2026, brought rows of their own (see
"Analytics and object storage" below). No owner's statements. Three constructed account reads were added on 9 December
2026, under `fixtures/accounts/`; see "Constructed reads" below. No scan folds them in, so `stack.rl`
holds Praxanto's code layer only.

| Repository | What, language | Deploys to | Calls (how) | Providers it reaches (how) |
|---|---|---|---|---|
| `praxanto-web` | Patient site and staff console; TypeScript, four workspaces (`apps/patient`, `apps/clinic`, `packages/auth`, `packages/api-client`) | Vercel, `cdg1` (two `vercel.json`) | `praxanto-gateway` (address written in `packages/api-client`) | Clerk (import `@clerk/clerk-react`, only inside `packages/auth`); Matomo Cloud (addresses `praxanto.matomo.cloud` and `cdn.matomo.cloud` in `apps/patient/src/analytics.ts`, setting `VITE_MATOMO_SITE_ID`) |
| `praxanto-gateway` | Public API; TypeScript | Fly.io, `cdg` | `praxanto-booking`, `praxanto-assistant` (settings `PRAXANTO_BOOKING_URL`, `PRAXANTO_ASSISTANT_URL`; the comment above each names the app's address) | Clerk (import `@clerk/backend`) |
| `praxanto-booking` | Appointments; Python | Fly.io, `cdg` | `praxanto-billing` (setting `PRAXANTO_BILLING_URL`) | Supabase (import `supabase`); Aiven for Apache Kafka (setting `KAFKA_BOOTSTRAP_SERVERS`, comment names it); Exoscale Simple Object Storage (address `sos-ch-gva-2.exo.io` in `app/referrals.py`, settings `EXOSCALE_SOS_BUCKET`, `EXOSCALE_SOS_KEY`, `EXOSCALE_SOS_SECRET`) |
| `praxanto-billing` | Invoices and payment links; Python | Fly.io, `fra` | none | Payflows (settings `PAYFLOWS_API_URL`, `PAYFLOWS_CLIENT_ID`, `PAYFLOWS_CLIENT_SECRET`); Aiven for PostgreSQL (setting `DATABASE_URL`) |
| `praxanto-assistant` | Suggests which kind of appointment to book; Python | Fly.io, `cdg` | none | Qovery AI gateway (settings `MODEL_GATEWAY_URL`, `MODEL_GATEWAY_KEY`); Amazon Bedrock (address `bedrock-runtime.eu-west-3.amazonaws.com` in code, setting `AWS_BEARER_TOKEN_BEDROCK`); Langfuse Cloud (address `cloud.langfuse.com` in code) |
| `praxanto-reminders` | Worker that reads booking events and sends reminders; Python | Fly.io, `cdg` | none; nothing calls it | Aiven for Apache Kafka (same setting); Resend (import `resend`); an SMS setting `SMS_API_URL` with nobody evidenced behind it, left as unknown on purpose |

Each repository has a README whose first line says it is a constructed example, a `.env.example` with
names only, and 3 to 7 short source files. No lockfiles, so these repositories have no package nodes.
The workspace label is not kept here: `workspaces.toml` at the repository root claims every directory
under `fixtures/reference-stack/` for the workspace "Praxanto" and marks it `constructed = true`.

## The chains

`→` is an import inside a repository, `⇒` a call to an app another repository deploys, `⟶` a provider hop.

```
1. Four of our own services, then a hidden hop
   web      apps/patient/src/main.tsx → book.tsx → packages/api-client/src/index.ts
   ⇒ gateway   src/server.ts → routes/appointments.ts → upstreams/booking.ts
   ⇒ booking   app/main.py → routes.py → billing_client.py
   ⇒ billing   app/main.py → invoices.py → payflows.py
   ⟶ Payflows (Payflows SAS, FR) ⟶ Amazon Cognito ⟶ Amazon.com, Inc. (US)

2. One provider, two routes
   web ⇒ gateway (upstreams/assistant.ts) ⇒ assistant  app/main.py → triage.py → model.py
     → gateway_route.py ⟶ Qovery AI gateway (BIRDSIGHT SAS, FR) ⟶ Amazon Bedrock ⟶ Amazon.com, Inc. (US)
     → bedrock_route.py ⟶ Amazon Bedrock, eu-west-3 (Paris)                      ⟶ Amazon.com, Inc. (US)
   Both also end at Claude models, made by Anthropic, PBC (US).

3. A provider hidden behind a shared package
   apps/patient/src/book.tsx, account.tsx and apps/clinic/src/schedule.tsx → packages/auth/src/index.ts
   ⟶ Clerk (Clerk, Inc.; the source does not state where it is incorporated)

4. A queue: two ends, no line between them
   booking app/events.py ⟶ Aiven for Apache Kafka (Aiven Oy, FI) ⟵ reminders app/consumer.py → mailer.py
   ⟶ Resend (Plus Five Five, Inc.; incorporation not stated)

5. Ownership that changed on a date
   assistant app/tracing.py ⟶ Langfuse Cloud ⟶ Langfuse (DE), acquired by ClickHouse, Inc. (US) on 2026-01-16

6. Storage in Switzerland, owned through Austria (added 10 December 2026)
   booking app/main.py → routes.py → referrals.py ⟶ Exoscale Simple Object Storage, ch-gva-2 (Geneva)
   ⟶ Exoscale (Akenes SA, Lausanne; where it is registered is not stated), a majority bought by
   A1 Digital International GmbH (AT) on 2017-08-30, owned by Telekom Austria AG (AT), controlled by
   América Movil (MX) since 2014-06-27

7. A provider that runs on another, by its own word (added 10 December 2026)
   web apps/patient/src/main.tsx → analytics.ts ⟶ Matomo Cloud (InnoCraft, NZ)
                                                  ⟶ AWS (Frankfurt, backups in Dublin) ⟶ Amazon.com, Inc. (US)
```

## Patterns

| Wanted | Where | Read today? |
|---|---|---|
| Three or more of our own services in a chain | Chain 1, four | The scan writes all three `CALLS` edges. `queries.py` follows one of them: "Across repositories" and "The longest chain" stop at the repository that reaches the provider and its direct callers. Smallest change, not made: let `ACROSS` and `LONGEST` in `queries.py` follow `CALLS` more than once. |
| A shared package that hides a provider | Chain 3 | Yes, inside one repository: the workspace import resolves and the what-if lists the files behind it. Across repositories, no: an import of another repository's package resolves to nothing. Smallest change: when an import names a package whose `package.json` or `pyproject.toml` sits in another scanned repository, write an edge to that repository's entry file. |
| Two routes to one provider, one through a gateway | Chain 2 | Yes |
| An EU-operated provider on a non-EU one | Chains 1 and 2 (Payflows, Qovery AI gateway) | Yes, from the seed's hops |
| A dependency with no import or HTTP call | Chain 4 | The two ends, yes. The link from `praxanto-booking` to `praxanto-reminders`, no. Both files hold the topic name `"appointments.booked"`. Smallest change: record the topic a file produces to or consumes from, and join repositories that share one on the same Kafka service. |
| Dated ownership (extra) | Chain 5 | Yes: `--as-of 2026-01-01` gives no answer for ClickHouse, Inc. |
| Ownership three companies deep, across three countries | Chain 6 | Yes: `--org "América Movil"` reaches the referral letters through Exoscale, A1 Digital and Telekom Austria; `--as-of 2017-01-01` gives no answer |
| A provider that names its own host | Chain 7 | Yes, from the seed's hop, quoted from InnoCraft's processing agreement. Where Matomo Cloud runs for `praxanto-web` stays an open question: the code writes no region, and the provider decides |

## Expected answers

Checked after the build against a throwaway store: all three print as written here.

1. `uv run python queries.py --only what-if --org "Amazon" --repo praxanto-assistant`
   Two rows: `Amazon Bedrock -> Amazon`, 1 file, high and medium; `Qovery AI gateway -> Amazon Bedrock ->
   Amazon`, 1 file, medium. Distinct files 2. Behind them 3 more files (1 at 1, 1 at 2, 1 at 3). Across:
   `praxanto-gateway -> praxanto-assistant`, 1 file, medium, 2 more files import it. "The longest chain"
   printed here stays the levelang one: that part of `queries.py` ignores `--repo` and picks the deepest
   import path in the whole store.
2. `uv run python queries.py --only what-if --org "Payflows" --repo praxanto-billing`
   One row: `Payflows -> Payflows`, 1 file, medium. Behind it 2 more files (1 at 1, 1 at 2). Across:
   `praxanto-booking -> praxanto-billing`, 1 file, medium, 2 more files import it. The longest chain:
   `praxanto-booking/app/main.py` → `routes.py` → `billing_client.py` calls the app `praxanto-billing`;
   `praxanto-billing/app/payflows.py` reaches Payflows. Two of our services, because of the limit above.
3. `uv run python queries.py --only what-if --org "Clerk" --repo praxanto-web`
   One row: `praxanto-web / packages/auth: Clerk -> Clerk`, 1 file. Behind it 5 more files (3 at 1,
   2 at 2). No "Across" section.
4. Added 10 December 2026: `uv run python queries.py --only what-if --org "América Movil" --repo praxanto-booking`
   One row: `praxanto-booking / (root): Exoscale Simple Object Storage -> Exoscale`, 1 file. Behind it 2 more
   files (1 at 1, 1 at 2). Across: `praxanto-gateway -> praxanto-booking`, then `praxanto-web ->
   praxanto-gateway`. With `--as-of 2017-01-01`: nothing in the scanned code reaches it. With `--org
   InnoCraft --repo praxanto-web`: one row, `praxanto-web / apps/patient: Matomo Cloud -> InnoCraft`, 2 files.
   Answers 1 to 3 print the same as before these two providers were added.

The four-service chain itself was checked with one read-only Cypher query on the same store. It returns
one row: `praxanto-web/packages/api-client/src/index.ts` ⇒ `praxanto-gateway/src/upstreams/booking.ts` ⇒
`praxanto-booking/app/billing_client.py` ⇒ `praxanto-billing/app/payflows.py` ⟶ Payflows ⟶ Amazon Cognito
⟶ Amazon (US).

Also checked: the what-if for "Amazon" in `move-together` prints the same with and without the fixture,
and the same as against `stack.rl`. The account section differs only by the five lines in open item 3.

## Constructed reads: a run from the domain

Written on 9 December 2026 so that every kind of move the lead makes can run from a clone, with no
network and no key. Each file has the shape of a saved read, carries `"constructed": true`, and says
"constructed for the Praxanto example; no such account exists" in every piece of evidence it produces.

| File | Has the shape of | Holds |
|---|---|---|
| `fixtures/accounts/cloudflare-praxanto.json` | a Cloudflare account read | The zone `praxanto.example`. `praxanto.example`, `www.` and `pro.` point at `cname.vercel-dns.com`, DNS only. `api.` points at `praxanto-gateway.fly.dev`, **proxied**. Resend's sending records for `send.` (MX `feedback-smtp.eu-west-1.amazonses.com`, SPF `amazonses.com`), DKIM and DMARC. Added on 10 December: on the apex, MX `mail.protonmail.ch` and `mailsec.protonmail.ch`, an SPF record including `_spf.protonmail.ch` and `spf.mailjet.com`, and two CAA records naming `letsencrypt.org` and `globalsign.com`. |
| `fixtures/accounts/vercel-praxanto.json` | a Vercel team read | Two projects built from `praxanto/praxanto-web` (root directories `apps/patient` and `apps/clinic`): `praxanto-patient` holds `praxanto.example` and `www.`, `praxanto-clinic` holds `pro.`. Latest production deployments in `cdg1`. |
| `fixtures/accounts/fly-praxanto.json` | a Fly.io organisation read | Five apps, each built from `praxanto/<app>`: gateway (two machines in `cdg`, **one in `fra`**; certificate for `api.praxanto.example`), booking (two in `cdg`), billing (one in `fra`), assistant (one in `cdg`), reminders (one in `cdg`). Setting names as in each `.env.example`; no values. |

Two hostnames the code writes have **real** public DNS reads, taken on 9 December 2026 with
`python -m resolve` and saved under `resolve/reads/`: `bedrock-runtime.eu-west-3.amazonaws.com` and
`cloud.langfuse.com`.

What the reads add that the code does not show, on purpose:

| | The code | The reads |
|---|---|---|
| `praxanto-reminders` | Nothing calls it, so no move from code reaches it. | The Fly.io read lists it, built from `praxanto/praxanto-reminders`. |
| Where the gateway runs | `fly.toml` names `cdg`. | Machines in `cdg` and `fra`. |
| Cloudflare | No file names it. | `api.praxanto.example` is proxied through it: requests to the gateway pass through Cloudflare. |
| `SMS_SENDER` | Set aside: no provider is evidenced behind the SMS settings. | Set in the running app, still tied to no provider. It stays unknown. |
| Langfuse Cloud | `cloud.langfuse.com` in code. | Real DNS: it answers through an AWS load balancer in `eu-west-1`. |
| Mail | Resend, through Amazon SES. | Mail is received by Proton Mail (Proton AG, Switzerland), under `.ch` (SWITCH), and Mailjet may send it (Sinch AB, Sweden). |
| Certificates | Nothing. | Only Let's Encrypt (ISRG, United States) and GlobalSign (GMO GlobalSign Holdings, Japan) may issue them. |

### Expected answers

Checked on 9 December 2026 against a scratch run, the agent's run (`runs/praxanto-domain.md`) and
the replay of each.

1. `uv run python -m lead start host praxanto.example --store <run>.live --journal <run>.jsonl`, then
   following every entry `lead` can follow, takes **11 moves** and reaches all six repositories:
   `read-zone`, two `read-account` (the Vercel team names `praxanto-web`, the Fly.io organisation the
   five others), two `resolve-host`, and six moves that each bring in one repository. Which of those six
   are `scan-repo` and which `find-app` depends on the order chosen. Read both accounts before any scan
   and all six are `scan-repo` (324 nodes, 502 relationships). The agent read the Vercel team, scanned
   `praxanto-web`, followed the four apps the code calls with `find-app`, and read the Fly.io
   organisation last (325 nodes, 503 relationships). Earlier counts, in the same two orders: 294 and 462,
   295 and 463 before Matomo Cloud and Exoscale were added on the evening of 10 December; 289 and 459,
   290 and 460 before the seed gained three AWS regions and two places that afternoon; 245 and 375,
   246 and 376 before the domain endings and the mail and certificate records that morning. Either way
   `praxanto-reminders` comes only from the Fly.io read, and `lead replay` rebuilds the same store.
2. `uv run python queries.py --store <run>.live --only account`: under "Running, and declared by a
   scanned repository", `praxanto-gateway ... in fra x1, cdg x2` followed by `differs: the deploy config
   names cdg; machines run in cdg, fra`. Under the zone, `api.praxanto.example: proxied through it -> the
   app praxanto-gateway`. Under `praxanto-reminders`, `set in the account, tied to no provider by the
   scan: SMS_SENDER`.
3. `uv run python queries.py --store <run>.live --only what-if --org "Cloudflare"`: `no file in the
   scanned code calls it`, then four lines under "In front of it": `praxanto-gateway` (requests pass
   through it) and three for `praxanto-web` (it answers the name only).
4. `uv run python -m lead trail praxanto-reminders --store <run>.live`: the lead, the zone, the Fly.io
   read, and the scan.
5. `uv run python queries.py --store <run>.live --only what-if --org "Sinch AB"`: `no file in the scanned
   code calls it`, then one line under "Named in a zone": `praxanto.example may send its mail through
   Mailjet (spf.mailjet.com): Mailjet -> Sinch AB`. With `--org "SWITCH"`, two lines: Proton Mail receives
   the zone's mail and may send it, `Proton Mail -> .ch registry -> SWITCH`. With `--org "GMO GlobalSign
   Holdings K.K."`, one: the zone may have its certificates issued by GlobalSign.

## Simulated providers: a run from connectors

Added on 10 December 2026 for the online entry (`docs/plans/simulated-providers.md`). A workspace starts
from nothing but connectors. `fixtures/sim/praxanto/scenario.json` is what the simulated providers answer
(`sim/`): a GitHub that lists `praxanto`'s six repositories and serves this folder's files as their
tarballs, a Cloudflare that serves the zone of `fixtures/accounts/cloudflare-praxanto.json`, and an AWS
account. The Fly.io and Vercel reads are the saved ones above. Every answer says it is constructed, and
every token and key in the scenario opens nothing anywhere else.

### The simulated AWS account

Read through `account/aws.py`, which signs each request (Signature Version 4) as AWS checks it; the fake
checks the signature against the scenario's secret. Three calls, all reads: STS `GetCallerIdentity`,
Resource Explorer `Search` in `eu-west-3`, and Bedrock `ListInferenceProfiles` (the account's own
profiles) in `eu-west-3`, where the code calls Bedrock.

| | Holds |
|---|---|
| The account | `444455556666`, read as the role `praxanto-readonly`. |
| Inference profile `praxanto-assistant` | In `eu-west-3`, an application inference profile copied from the system profile `eu.anthropic.claude-sonnet-5-5`, so a request to it may be served in `eu-central-1`, `eu-north-1`, `eu-south-1`, `eu-south-2`, `eu-west-1` or `eu-west-3`. Those are the destinations AWS's model card for Claude Sonnet 5.5 gives for the EU profile from `eu-west-3`, read on 10 December 2026. |
| S3 bucket `praxanto-exports` | In `us-east-1`. |
| IAM role `praxanto-readonly` | Global, so it is counted and not kept. |

The profile is named after the repository, so the read joins it to the code's Bedrock use by name and by
the region the code calls. A real account need not name its profiles that way. Nothing joins the bucket:
no file names it.

What the AWS read adds that the code does not show, on purpose:

| | The code | The read |
|---|---|---|
| Where Claude is served | `bedrock-runtime.eu-west-3.amazonaws.com`: Paris. | Through the profile, any of six EU regions: Frankfurt, Stockholm, Milan, Spain, Ireland, Paris. All six are in the EU. |
| `praxanto-exports` | No file names it. | An S3 bucket in `us-east-1`, Northern Virginia. What it holds was not read. |

### Expected answers

Checked on 10 December 2026 with `tests/test_sim.py` and a scratch workspace.

1. A workspace with all five connectors attached (GitHub, Cloudflare and AWS simulated, Fly.io and Vercel
   saved), followed in rank order, takes **13 moves**: `list-repos`, six `scan-repo`, four
   `read-account` and two `resolve-host`. It ends with nothing left to follow, at 330 nodes and 519
   relationships (300 and 479 before Matomo Cloud and Exoscale were added). The live reads are saved in the workspace's `reads/accounts/`, and a replay with no fake
   answering gives the same store.
2. `uv run python queries.py --store <workspace>.live --only account`, under "Running, and declared by a
   scanned repository": `praxanto-assistant (praxanto-assistant): an Amazon Bedrock inference profile
   (anthropic.claude-sonnet-5-5), active; asked in eu-west-3, it may serve a request in eu-central-1,
   eu-north-1, eu-south-1, eu-south-2, eu-west-1, eu-west-3`, then `differs: the code calls Bedrock in
   eu-west-3; through the profile a request may be served in` the same six. Under "Held in an account,
   and named by no file in the scanned code": `praxanto-exports (AWS 444455556666): an S3 bucket, stored in
   us-east-1 (Northern Virginia)`.
3. `uv run python queries.py --store <workspace>.live --only what-if --org Amazon`, under "In an account":
   the bucket, "stored in us-east-1 (Northern Virginia); no file in the scanned code names it", through
   `AWS -> Amazon`, and the profile, "a request to it may be served in" the six regions, "the code of
   praxanto-assistant names eu-west-3", through `Amazon Bedrock -> Amazon`. With `--org Anthropic`, the
   profile alone, through `Amazon Bedrock -> Claude models -> Anthropic`. With `--repo praxanto-assistant`,
   the profile alone: the bucket belongs to the account, not to a project. The What breaks page shows the
   same, in its answer, its numbers ("In an account"), its panel and its table.

## Analytics and object storage

Added on 10 December 2026, so that two more kinds of answer come from the code: a company owned through
other companies in other countries, and a provider that says which provider it runs on. Both are found by
the address written in the code, the way the Bedrock and Langfuse addresses are.

| Repository | File | Writes | Found as |
|---|---|---|---|
| `praxanto-web` | `apps/patient/src/analytics.ts`, started from `main.tsx` | The tracker Matomo gives a Cloud account: hits to `https://praxanto.matomo.cloud/`, the script from `https://cdn.matomo.cloud/praxanto.matomo.cloud/matomo.js` | Matomo Cloud, operated by InnoCraft (New Zealand). Its processing agreement says it runs on AWS in Frankfurt, with backups in Dublin: a hop to AWS, so Amazon's what-if gains `Matomo Cloud -> AWS -> Amazon`. No region is in the code, so Where it runs keeps it on the shelf, where the provider decides |
| `praxanto-booking` | `app/referrals.py`, used by `routes.py` | Referral letters a patient attaches to a booking, in a bucket at `https://sos-ch-gva-2.exo.io` | Exoscale Simple Object Storage in `ch-gva-2`, a pin in Geneva. Exoscale (Akenes SA, Lausanne) is majority-owned by A1 Digital International GmbH since 2017-08-30, which Telekom Austria AG owns, which América Movil (Mexico) controls since 2014-06-27 |

Each address ends under a registry the seed already holds: `matomo.cloud` under `.cloud`, `exo.io` under
`.io`. The client in `referrals.py` is `minio`, which the seed does not name, so the import says nothing; an
S3 client from AWS would have read as AWS. The saved Fly.io and Vercel reads gained the new setting names,
so they still match each `.env.example`. A scan opens two questions: where Matomo Cloud runs for
`praxanto-web`, and where Exoscale's company is registered. The seed's sources are in its comments and
rows; the ones read for Exoscale's owners are Telekom Austria's release of 30 August 2017, its notice of
30 June 2014 and RCR Wireless of 26 July 2023.

## Rebuilding the store with the fixture

```bash
uv run python -m scan demo-repos/* fixtures/reference-stack/*/ --store stack.live
```

With `--store stack.rl` it replaces the committed store. Either way it appends the eleven questions of
open item 2 to `memory/journal.jsonl`.

## Open items for Alex

1. **Where it lives.** `fixtures/reference-stack/<repo>/`, committed, works. The scan names a repository
   after its folder, so `uv run python -m scan demo-repos/* fixtures/reference-stack/*/` gives six
   repositories named `praxanto-*`. They sort after `demo-repos`, so the scan order of the real
   repositories does not change. They have no `.git`, so their commit is empty.
2. **A scan that includes the fixture writes outside it.** `memory/journal.jsonl` gains eleven new
   questions, `q81` to `q91` (ten regions not written down, one unknown setting), whatever `--store` says.
   The check for this spec ran against a copy of the journal, so the real one is unchanged. Whoever
   rebuilds `stack.rl` commits those lines with it.
3. **The account section gains five lines.** The five Fly apps appear under "Declared by a deploy
   config, and not in the organisations read". That is true and will sit in the Levelang view until
   workspaces filter it. A chain of our own services can only be read from `*.fly.dev` addresses, so
   they cannot move to another host.
4. **Totals will count the six repositories**: the memory section's "provider needs … met by … lookups"
   line and the counts in the README. Until a workspace filter exists these mix invented and real.
5. **The agent cannot record a fact about a fixture repository**: `memory/` checks quotes only under
   `demo-repos/`.
6. **The Qovery AI gateway** is in the seed as a hackathon gateway. The fixture uses it as a product a
   company buys, because it is the only gateway the seed holds.
7. **No missing provider blocks the build.** An SMS provider is the one I wanted and the seed lacks; the
   fixture leaves that setting unattributed instead.
8. **Addresses of our own apps** go in a comment above the setting (read at medium confidence) to keep
   `.env.example` files free of values. Written as a default value they would read at high confidence.
