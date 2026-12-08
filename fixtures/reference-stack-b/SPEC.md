# Reference stack B: spec

**A constructed example.** Flanova is an invented company: no such company, product or deployment
exists (one web search on 8 December 2026 found no company of that name). It is a second, smaller
stack beside `fixtures/reference-stack/` (Praxanto), built so the same questions can be asked of two
stacks that stand differently under the lens. It is not Praxanto at another time, neither stack is
presented as better, and no provider here stands in for one there. No comparison figure about real
repositories may be taken from it.

**The company.** Flanova, in Tours, sells audio walks: a visitor picks a walk through a town, pays for
it and listens to a narration of the places on the route.

Status: built on 8 December 2026 and checked against a throwaway store. Nothing here is in `stack.rl`.

## Repositories

Three, in `fixtures/reference-stack-b/<name>/`. Code layer only.

| Repository | What, language | Deploys to | Providers it reaches (how) |
|---|---|---|---|
| `flanova-web` | The website; TypeScript | Scaleway Serverless Containers (a comment in `docker-compose.yml`) | Scaleway Serverless Containers, `fr-par` (the address of the Flanova API, written in `src/api.ts`); Hanko Cloud (the tenant's address in `src/account.ts`, a placeholder id) |
| `flanova-api` | Catalogue and purchases; Python | Scaleway Serverless Containers (same) | Aiven for PostgreSQL (setting `DATABASE_URL`); Aiven for Apache Kafka (setting `KAFKA_BOOTSTRAP_SERVERS`); Mollie (import `mollie`, setting `MOLLIE_API_KEY`); Scaleway Object Storage, `fr-par` (bucket address in `app/audio.py`); Scaleway Transactional Email, `fr-par` (setting `SCW_SECRET_KEY`; the region from the default given to `SCW_DEFAULT_REGION` in `app/receipts.py`); Hanko Cloud (setting `HANKO_API_URL`) |
| `flanova-narrator` | Worker that writes, speaks and stores a narration; Python | Scaleway Serverless Containers (same) | Aiven for Apache Kafka (same setting); Overpass API (address in code); Mistral API (import `mistralai`); Gradium (settings `GRADIUM_API_URL`, `GRADIUM_API_KEY`); Scaleway Object Storage, `fr-par` (address in code, settings `SCW_ACCESS_KEY`, `SCW_SECRET_KEY`) |

Each README's first line says it is a constructed example. `.env.example` files hold names only.

## The chains

`→` is an import inside a repository, `⇒` a call to another of our services, `⟶` a provider.

```
web  src/main.ts → walks.ts, checkout.ts → api.ts ⇒ api (its address is on Scaleway, fr-par)
                 → account.ts  ⟶ Hanko Cloud (Hanko GmbH, DE) ⟶ AWS (Amazon.com, Inc., US) or Hetzner (Hetzner Online GmbH, DE)
api  app/main.py → routes.py → db.py        ⟶ Aiven for PostgreSQL (Aiven Oy, FI)
                             → payments.py  ⟶ Mollie (Mollie B.V., NL) ⟶ Google Cloud, in part (Alphabet Inc., US)
                             → audio.py     ⟶ Scaleway Object Storage, fr-par (Scaleway SAS, FR)
                             → jobs.py      ⟶ Aiven for Apache Kafka (Aiven Oy, FI)
                             → receipts.py  ⟶ Scaleway Transactional Email, fr-par
                             → session.py   ⟶ Hanko Cloud
narrator  app/worker.py                     ⟵ Aiven for Apache Kafka
          → places.py   ⟶ Overpass API (FOSSGIS e.V., DE)
          → script.py   ⟶ Mistral API (Mistral AI, FR) ⟶ Microsoft, Google Cloud or CoreWeave (all US)
          → voice.py    ⟶ Gradium (Gradium, FR) ⟶ AWS (Amazon.com, Inc., US) or Scaleway (FR)
          → storage.py  ⟶ Scaleway Object Storage, fr-par
```

## What the scan does not read here

| What | Why | Smallest change, not made |
|---|---|---|
| The call from `flanova-web` to `flanova-api` | A call between repositories is recognised only when the callee is a Fly app (`*.fly.dev`). The graph shows the web file using Scaleway Serverless Containers in `fr-par`, not calling `flanova-api`. | Let a seed row say at which address a platform serves an app, and let a deploy declare the app's name. |
| Which cloud the Aiven services run on | Both `.env.example` files say "created in the Aiven cloud aws-eu-west-3". Aiven's rows carry no cloud, so the scan cannot attach a region to them, and the question "where does Aiven for PostgreSQL run" stays open. | A setting the scan reads for an Aiven cloud name, split into a cloud and a region. |
| Where the three deployments run | A deployment read from a compose comment carries no region. | Read a region for a deployment from a setting in the same file. |
| The queue link from `flanova-api` to `flanova-narrator` | As in Praxanto: two ends, no line. | As in Praxanto. |
| The address the email is sent to, `api.scaleway.com` | Every Scaleway API shares that host, so it is not a pattern in the seed and the scan lists it as a hostname it does not know. The email service is recognised from the comment above its settings (medium), and its region from the region setting. | Let a seed row match an address by host and path. |
| The S3 client a team would normally use | `import boto3` is attributed to AWS whatever endpoint it is pointed at, so `flanova-narrator` uses the `minio` client to reach Scaleway Object Storage and no AWS edge appears. | Attribute an S3 client by the endpoint it is given, when one is written. |

## What the seed says about these providers

Rows added to `seed/providers.toml` for this stack, all read on 8 December 2026: the organisations
Scaleway, Mollie, Hanko and Hetzner; the services Scaleway Serverless Containers, Scaleway Object
Storage, Scaleway Transactional Email, Mollie, Hanko Cloud, Hanko (the software, which can be run by
anyone), Google Cloud and Hetzner (the last two have no pattern and exist as the far end of a hop);
the hops from Mollie to Google Cloud and from Hanko Cloud to AWS and to Hetzner; the place Kiel;
and, for two operators that were already in the table, the hops from Mistral API to Microsoft, Google
Cloud and CoreWeave and from Gradium to AWS and to Scaleway, with the organisations Microsoft and
CoreWeave and three more services that exist only as the far end of a hop; the cloud `scaleway` with the regions `fr-par` and `nl-ams`; three open questions. No
existing row was changed.

| Operator | Entity, where incorporated | Parent | Where it runs, as far as a page says |
|---|---|---|---|
| Scaleway | SCALEWAY SAS, FR (legal notice; company register) | "A subsidiary of the iliad Group" on its about page, no entity and no date, so none is recorded and a question is open | "hosted in our datacenters"; the data centre business was carved out into Opcore SAS in 2023 and no page read says whose buildings `fr-par` runs in. No hop recorded. |
| Mollie | Mollie B.V., NL (user agreement; GLEIF) | None stated; GLEIF records it as not public. A question is open. | The sub-processor list names Google Cloud Platform for disputes, invoicing and receipt capture. Where the payments API runs is not stated. Hop recorded, marked "in part". |
| Hanko | Hanko GmbH, DE (legal notice; terms) | None named on the pages read; the register's shareholder list was not read | The data processing agreement authorises Amazon Web Services EMEA SARL and Hetzner Online GmbH for cloud hosting, both in Germany, and says a listed company is not necessarily in use yet. Two hops recorded. |
| Aiven | existing row | existing row | On a cloud the customer chooses, by Aiven's own pages. The existing rows record no hop; a change is proposed, not made. |
| Mistral AI | existing row | existing row | Its sub-processor list names Microsoft, Google and CoreWeave for the API, and "Mistral Compute" in France without saying whose it is. Three hops recorded; none for Mistral Compute. |
| Gradium | existing row | existing row | Its privacy page names Amazon Web Services and Scaleway as hosts. Two hops recorded. Its trust centre lists Google Cloud Platform from 9 December 2026; no hop for that yet. |
| FOSSGIS e.V. | existing row | existing row | Not stated on a page that could be read. |

## How the stack stands, as checked

An illustration on a constructed example, from the store as scanned on 8 December 2026. Of the ten
hosted services the three repositories reach, none has an operator whose group parent is incorporated
outside the EU; four (Gradium, Hanko Cloud, Mistral API, Mollie) are EU-operated with a recorded hop to
a company incorporated outside the EU; six are EU-operated with no hop recorded, which for Aiven is a
gap in the seed and not a finding about it; none has an operator whose incorporation the source does not
state. Section 1 of `queries.py` names Flanova repositories under Amazon, Google, CoreWeave and Microsoft.

## Rebuilding the store with both fixtures

```bash
uv run python -m scan demo-repos/* fixtures/reference-stack/*/ fixtures/reference-stack-b/*/ --store stack.live
```

This appends new questions to `memory/journal.jsonl`, as the first fixture does: twelve for these
repositories (all of the kind "where does it run") and three from the new seed rows.
