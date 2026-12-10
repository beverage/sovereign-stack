# Simulated providers: an online run, from connectors to an exported graph

Status: planned on 10 December 2026, not built. Features freeze on Friday 11 December, morning, Paris time.
The Devpost deadline is Friday 11 December, 18:00 PST.

The deliverable is online, at the hosted site. A judge brings one key, makes a workspace, connects
simulated providers, grows the graph from the chat, and exports it. The providers are simulated: a GitHub,
a Cloudflare and an AWS that answer the way the real ones do, for the constructed Praxanto example
(`fixtures/reference-stack/SPEC.md`). No such company, account, zone or repository exists.

## 1. What a judge does

1. Opens the hosted site, clicks **New workspace** and pastes a Mistral key. The key stays in that browser
   tab and is sent with each request that needs it. It is never written anywhere, and it never appears in a log.
2. Sees a shelf of connectors, each labelled "Simulated: Praxanto's accounts. No such company exists":
   GitHub, Cloudflare, AWS, and Fly.io and Vercel (section 3). The token field is already filled in. Connect
   makes the same "who am I" call it would make against the real provider and shows what it may read:
   "Connected as praxanto, read-only".
3. Types **run** in the chat. The agent loop (A4) runs on their key. Each move appears in the chat as a short
   card, and the two views grow beside it.
4. Asks a question, such as "What if Amazon goes dark?". The Ask design (`ask.py`) changes the view.
5. Clicks **Export** (section 6).

```
┌ Praxanto ─────────────────────────────────────────────────────── [Export ▾] ┐
│ Connectors         │ [Where it runs] [What breaks]  │ Chat                   │
│ ● GitHub    sim ✓  │                                │ > run                  │
│ ● Cloudflare sim ✓ │   (the existing views,         │ m1 GitHub lists 6      │
│ ● AWS       sim ✓  │    growing as each move lands) │    repositories        │
│ ○ Fly.io    saved  │                                │ m2 scanned praxanto-web│
│ ○ Vercel    saved  │                                │ > what if Amazon…      │
└────────────────────┴────────────────────────────────┴────────────────────────┘
```

## 2. Decisions

Decided on 10 December 2026:

- The deliverable is online.
- **The domain endings** go in (section 7).
- **Three findings in the simulated Cloudflare zone** go in: a sender of its mail, its mail servers, and who
  may issue its certificates (section 8).

Open, each with a recommendation:

1. **How the fakes work.** At the wire (recommended): each fake answers the provider's real endpoints, and
   the existing readers read it. The alternative is saved reads presented as connectors: an afternoon
   cheaper, but the reader code would never run.
2. **What the simulated AWS account shows.** Proposed: the code names Bedrock in `eu-west-3`, but the account
   calls Claude through an EU cross-region inference profile, so requests may be served in other EU regions.
   It also holds an S3 bucket in `us-east-1` that no file names. Both change Praxanto's spec.
3. **Who may make a workspace.** Anonymous (recommended): the unguessable `/i/<id>/` link is the key, with
   a cap per visitor address and deletion after a few days. A real "Sign in with GitHub" next to a
   simulated GitHub connector would confuse people.
4. **Whether the chat makes moves.** `ask.py`'s design says it makes none. Recommended: keep that. The chat
   box sends "run", "keep going" and "follow X" to the existing agent endpoint and shows its moves as
   cards. Everything else goes to `/ask`.
5. **Fly.io and Vercel.** Their readers go through the providers' command-line tools, so a wire-level fake
   does not fit them. Recommended: keep them on the shelf, backed by the constructed reads in
   `fixtures/accounts/` and labelled "saved read". That keeps the machines in `cdg` and `fra` and
   `praxanto-reminders`, which only the Fly.io read reaches.

Not agreed yet: new providers in the code fixtures (a Matomo Cloud script in `praxanto-web`, an Exoscale
bucket in `praxanto-booking`).

## 3. The simulated providers

One module, `sim/`, mounted in `serve.py` under `/sim/github/…`, `/sim/cloudflare/client/v4/…` and
`/sim/aws/…`. The readers reach it over HTTP, the way they reach a real provider. One scenario folder,
`fixtures/sim/praxanto/`, holds what all three answer from. It is built on the existing spec, so its
expected answers still hold. Every response, and every piece of evidence it produces, carries the existing
constructed label. No real logos are used.

| Fake | Answers | Reader | What only this connector finds |
|---|---|---|---|
| GitHub | `/user`, and what `github.py` already asks for: an owner's repositories, one repository, a tarball packed from `fixtures/reference-stack/*` | `github.py`, with its base address made switchable | All six repositories, including `praxanto-reminders`, which nothing calls |
| Cloudflare | `/user/tokens/verify`, `/zones`, `/zones/{id}/dns_records`, `/accounts/{id}/pages/projects` | `account/cloudflare.py`, with its base address made switchable and CAA records kept (section 8) | `api.praxanto.example` passes through Cloudflare, though no file names it (in the spec already), and the three findings of section 8 |
| AWS | STS `GetCallerIdentity`, Resource Explorer `Search`, Bedrock `ListInferenceProfiles` | **New.** Requests signed with the standard library (about 40 lines), no boto3 | Open decision 2 |

## 4. Changes to the engine

- **A move that reads an account live.** Today `read-account` only folds in a saved read. The new move calls
  the reader, saves the result in the investigation's `reads/accounts/` (the folder exists, and nothing
  writes to it yet), then folds it in. A replay reads the saved file, so `lead replay` still gives the same
  store.
- **Connectors as starting points.** Attaching a connector records it in the investigation's folder, and the
  frontier gains an `account:` entry for it. A workspace can then start from its connectors instead of
  from one lead.
- **`connectors.toml`.** AWS is marked `declined` there, with the owner's words "Nothing uses AWS directly".
  That was about the owner's real stack. A simulated AWS reader needs its own entry, or that line needs a
  note.
- **The word "workspace".** In the views, `ws` already means a group of repositories (`workspaces.toml`).
  Use "workspace" on screen only, and keep "investigation" underneath.

## 5. The chat

See open decision 4. The chat session's code and this one meet only in the chat box. That session needs
to know the box will host a second kind of turn: a run, whose moves arrive as cards.

## 6. Export

A zip of three files:

- `journal.jsonl`, which `lead replay` rebuilds into the same store;
- the Relate store itself (`relate clone` copies one);
- `graph.cypher`, which loads into Neo4j or Aura. It chooses nodes the way `hosted/aura_copy.py` does
  (`hosted/aura-scope.cypher`). `relate push` can copy to an Aura instance directly, so a later version
  could offer "Copy to your Aura" with the judge's own credentials.

## 7. The domain endings

Every hostname depends on the registry of its ending, and no file names that registry. The registry
decides whether the name keeps resolving. This layer adds that dependency, with IANA's delegation record
as the source for each ending. It gives the map arcs that do not run from Europe to the United States.

### What the store holds

`stack.rl` holds 32 public DNS reads (`Resolution`) and 9 hostnames from zones (`Host`). Their endings:

| Ending | Hostnames in `stack.rl` | Who runs it | Checked |
|---|---|---|---|
| `.ai` | `api.mistral.ai`, `api.gradium.ai`, `api.featherless.ai` | The Government of Anguilla is the manager (IANA). Identity Digital (US) has run the technical side since October 2024 | yes |
| `.io` | `api.payflows.io`, `app.payflows.io`, `api.elevenlabs.io` | The British Indian Ocean Territory's code. The UK and Mauritius signed a treaty in May 2025 to hand over the Chagos Islands. It is not in force, and one source says the UK bill lapsed on 29 April 2026. If the code `IO` is retired, ICANN's rule is a five-year phase-out | yes; read the IANA record for the sponsoring organisation |
| `.cloud` | `callable-m07nokyo.livekit.cloud` | Aruba PEC S.p.A. (Italy), part of Aruba S.p.A. | yes |
| `.stream` | `afterflow.stream`, `www.afterflow.stream` | dot Stream Limited (ICANN). One directory site puts it in Gibraltar; nothing else confirms that | operator yes; country no |
| `.co` | `huggingface.co`, `xlnswexlackcxwmjmcth.supabase.co` | Colombia's ending | read IANA |
| `.de` | `overpass-api.de` | DENIC eG (Germany) | read IANA |
| `.dev`, `.app` | `connect.composio.dev`, `u.expo.dev`, the two `fly.dev` names, the `levelang.app` names | Google (US) | read IANA |
| `.com`, `.net` | the rest | Verisign (US) | read IANA |
| `.host` | `exp.host` (Expo) | Radix (Cayman Islands, per IANA) | read IANA |
| `.ch` | `mail.protonmail.ch` (the zone finding below) | SWITCH (Switzerland) | read IANA |
| `.org` | `letsencrypt.org` (the zone finding below) | Public Interest Registry (US) | read IANA |

So the Mistral API, Gradium and Payflows, three French providers, depend on Anguilla's registry and the
Chagos Islands' code, with no US hop.

`praxanto.example` has no registry: `.example` is reserved for examples (RFC 2606). The layer says so
rather than leaving the ending out. In the Praxanto example, the layer adds little unless its code names
hosts under other endings. The real stacks gain the most.

### The model (as built, 10 December)

- A seed table, `[[ending]]`: the ending, its manager (an organisation in the seed, with its office at the
  address IANA gives), the technical operator by name, the territory for a country ending, the IANA URL as
  `source`, and `as_of`. A note for `.io`'s treaty and for anything that is not settled. Thirteen endings.
- The loader makes one service per ending, `.ai registry`, of kind `registry`, operated by its manager with
  the role `registry manager`. It then derives `Service -[:NAMED_UNDER]-> registry` from the seed's own
  hostnames: every hosted service whose hostnames end in a listed ending. This covers every service the code
  reaches, not only the 32 hostnames with a DNS read, and needs no DNS read at all.
- A zone read adds `Zone -[:NAMED_UNDER]-> registry` for the zone's own name.
- **What-ifs follow it; the exposure lens does not.** `queries.HOPS` and the lead's hops include
  `NAMED_UNDER`, so "What breaks if the Government of Anguilla goes dark" finds the code through Mistral,
  Gradium and Featherless. `queries.CONTROL`, the hops of the "group parent outside the EU" headline, leaves
  it out: a registry holds a name, it does not control the provider.
- **The map.** A fourth lens, "Named under", next to "Controlled by" and not part of it: each dependency
  draws an arc to the manager of each of its hostnames' endings. Putting the endings on "Controlled by" would
  have drawn a line to Reston from almost every dependency. The country outlines leave out Anguilla, the
  British Indian Ocean Territory and Gibraltar; the arcs run between `[[place]]` points, so they draw all
  the same. The world view widens to take in every company any lens draws a line to (Tokyo, Diego Garcia).

## 8. Three findings in the simulated Cloudflare zone

The zone `praxanto.example` gains three sets of records. They go in the simulated Cloudflare's answers and
in `fixtures/accounts/cloudflare-praxanto.json`, so the offline path finds them too.

| Records | What they say | Leads to |
|---|---|---|
| SPF: `include:spf.mailjet.com` on `praxanto.example` | Marketing mail is sent through Mailjet | Mailjet, which Sinch AB (Sweden) has owned since 7 December 2021 (through Pathwire) |
| MX: `mail.protonmail.ch`, `mailsec.protonmail.ch` on `praxanto.example` | Staff mail is received by Proton | Proton AG (Geneva). It is moving most of its servers to Germany and Norway, starting with Lumo, because of a proposed Swiss surveillance law |
| CAA: `0 issue "letsencrypt.org"` and `0 issue "globalsign.com"` on `praxanto.example` | Only Let's Encrypt and GlobalSign may issue its certificates. Both, because the Vercel and Fly.io certificates come from Let's Encrypt | GlobalSign, through GMO GlobalSign Holdings K.K., part of GMO Internet Group (Tokyo). Puts Japan on the "Controlled by" lens, through a dependency that is named only in the zone |

What has to change:

- **The reader.** `account/cloudflare.py` keeps CNAME, MX and NS targets and SPF includes. It also has to
  keep the issuer of each CAA `issue` and `issuewild` record.
- **The join.** `account/__init__.py` stores a zone's MX targets and SPF includes as properties (`mail`,
  `senders`) and joins neither to a service. Add one join per kind, through `seed.by_host`:
  `Zone -[:RECEIVES_MAIL_AT]-> Service`, `Zone -[:SENDS_MAIL_VIA]-> Service`,
  `Zone -[:CERTIFICATES_FROM]-> Service`.
- **The seed.** Services Mailjet, Proton Mail and GlobalSign, with the hostnames above. Organisations Sinch
  AB (SE), Proton AG (CH) and the GMO companies (JP). Acquisitions: Mailjet by Sinch, completed
  2021-12-07; GlobalSign by GMO, in 2006 or 2007 (the sources disagree: record both). Proton's move as a
  dated note on where it runs.
- **The real zones change too.** The `levelang.app` zone already lists `amazonses.com` among its senders,
  and Cloudflare's mail routing and `feedback-smtp.eu-west-1.amazonses.com` among its mail servers. The new
  joins turn those into edges, which needs a seed row for Amazon SES. Say so in the commit.
- **The views (as built).** What breaks for Sinch AB, Proton AG or GMO: "no file in the scanned code calls
  it", then "Named in a zone", as Cloudflare's "In front of it" does: in the answer, the numbers, the panel,
  the table and `queries.py --only what-if`. On the map, each service a zone names is a dependency of the
  zone, on the shelf (no region), so its company gets an arc under every lens: Stockholm, Geneva, Tokyo.
- **The spec.** `fixtures/reference-stack/SPEC.md` lists the new records and the new counts: still 11 moves;
  289 nodes and 459 relationships with both accounts read first, 290 and 460 in the agent's order.

## 9. Order of work

Rough sizes, about 17 hours in all:

| Piece | Rough time |
|---|---|
| Domain endings: seed table, the rule, places, views | 1–2 h |
| The three zone findings: reader, joins, seed, fixture, spec | 1.5 h |
| GitHub and Cloudflare fakes | 2–3 h |
| AWS reader and fake | 3 h |
| The live account-read move, and connectors as starting points | 2 h |
| The setup screen | 2 h |
| Chat routing | 1–2 h |
| Export | 1 h |
| Deploy, and a check from start to end on the hosted site | 2 h |

If time runs short: do the domain endings and the zone findings first, since they add to the real stacks
as well. Ship AWS as a saved read and fake its wire later. Export only the journal and the Cypher file.

## 10. Sources

Read on 10 December 2026.

- `.ai`: <https://www.iana.org/domains/root/db/ai.html>,
  <https://domainnamewire.com/2024/10/15/identity-digital-inks-ai-domain-deal-with-anguilla/>
- `.io`: <https://www.icann.org/en/blogs/details/the-chagos-archipelago-and-the-io-domain-14-11-2024-en>,
  <https://www.namesilo.com/blog/en/domain-names/what-happens-to-io-domains-the-chagos-agreement-and-your-options>
- `.cloud`: <https://www.iana.org/domains/root/db/cloud.html>
- `.stream`: <https://www.icann.org/en/about/agreements/registries/stream>
- Mailjet and Sinch: <https://sinch.com/news/sinch-acquires-mailgun-and-mailjet/>
- Proton: <https://heise.de/-10538664>
- GlobalSign and GMO: <https://www.gmogshd.com/english/aboutus/history/>, <https://gmo.jp/en/news/article/435>

Checked too, for the fixtures not agreed yet:

- Exoscale: <https://www.telecomtv.com/content/industry-announcements/a1-digital-acquires-swiss-cloud-provider-exoscale-28170/>,
  <https://www.rcrwireless.com/20230726/carriers/america-movil-increases-ownership-telekom-austria>
- Matomo Cloud: <https://matomo.org/faq/new-to-piwik/who-is-innocraft/>,
  <https://matomo.org/matomo-cloud-privacy-policy/>
