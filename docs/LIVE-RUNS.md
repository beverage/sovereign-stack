# Live agent runs on the visitor's own key: a design

**Status: a design, not built.** It waits for Alex's go. The hosted version today serves the committed
store read-only (README.md, "The hosted version"); nothing in it calls a model.

**Superseded on 9 December 2026 by `docs/plans/hosted-accounts.md`.** This design rests on a
misreading. The rules' line about judges' own keys is about the setup instructions for running the
project locally. A key held as a server secret is neither committed nor shared, and the rules ask for
features that need a key to be "shown working in your demo video or demo link". So in the new plan the
agent's loop runs on the server, on a Mistral key: the judge's own when they run it locally, ours on the
hosted version. The four tools, the budget and the limits on untrusted repositories below carry over.

The goal: a judge opens the hosted page, gives a lead and their own API key, and watches the agent grow
a graph from that lead, as the recorded runs in `runs/` show it. The rules say judges bring their own
keys for paid services and that no key or access code is shared with the submission, so the page never
holds ours.

## The shape

The agent today is a coding agent with a shell (agent/START.md). That cannot be offered to strangers on
a server: a shell, a stranger's model and text from an untrusted repository add up to running whatever
the repository's text asks for. The hosted run keeps what makes the local one safe, that **the agent
chooses and code does every read and every check**, and takes away the shell. The model gets four tools
and nothing else:

| Tool | What the server does |
|---|---|
| `frontier()` | Runs `lead frontier --json` on the run's store and returns the entries |
| `follow(entry_id)` | Refuses an id that is not on the current frontier; otherwise runs `lead follow <id>` and returns what it found |
| `trail(name)` | Runs `lead trail <name>`: how the run knows about a provider |
| `read_cypher(statement)` | A read-only query on the run's store, under the same limits as the public Query API |

The model never writes Cypher that changes anything, never names a file or a URL to fetch, and never
sees a command line. What it can do wrong is choose a poor entry, which the budget of moves bounds.

## Where it runs

**The loop runs in the visitor's browser; the moves run on the server.**

- The page calls the model provider directly from the visitor's tab, with the visitor's key. Our server
  never receives the key, so "never stored" holds because the key never arrives, not because a log was
  switched off.
- Each tool call the model makes is a request from the page to our server: `POST /runs` (start from a
  lead), then `GET /runs/<id>/frontier`, `POST /runs/<id>/follow`, and so on. These carry no key.
- The pages already draw a store while it grows (serve.py polls it). A run's store is one more store to
  follow, so the what-breaks page and the map show the run as it is made, with its moves listed beside.

The other way, a loop on the server with the key sent along for the run, is simpler for the page but
puts the key through our server and its logs. It is the fallback if the provider refuses calls from a
browser.

## Model and provider

- **Provider: Anthropic. Model: `claude-opus-5-5`** (Claude Opus 5.5), at the default effort, with
  adaptive thinking. Tools are offered with `tool_choice: auto` and `strict: true`: this model refuses
  a forced tool choice. Server-side fallbacks on a refusal are on, as Anthropic recommends for this model.
- From a browser, Anthropic's SDK has an option that allows it (`dangerouslyAllowBrowser`, which sends
  the direct-browser-access header). **To confirm before building:** that the API answers such calls,
  and what the page must send.
- The final product's agent is Mistral Vibe (handoff, decision 4). A second provider is a second client
  in the page with the same four tools; it is left for after the deadline, and the README names exactly
  one provider and one model for judges.
- Cost to the visitor: a run is the budget of moves (eight by default, at most twelve), each one model
  turn with the frontier as input. The page shows the token count of each turn as it comes back.

## The key

- Entered in one field on the run panel: `type="password"`, `autocomplete="off"`, with the provider and
  the model named beside it and a link to where such a key is made.
- Held in a variable in that tab only. Never in the address, never in `localStorage` or a cookie, never
  in a request to our server. Closing or reloading the tab forgets it; a "forget the key" button clears
  it at once.
- The page loads no script from anywhere but our server, and its Content-Security-Policy allows
  connections only to our server and the provider's API (`connect-src 'self' https://api.anthropic.com`),
  so no other script on the page can read the field or send it elsewhere.

## Leads, and the limits on untrusted repositories

**Version 1 needs no cloning.** The leads are the public fixtures already in the repository (the
Praxanto and Flanova stacks; `fixtures/` would be added to the image): the run grows a store from code that is in git, so the answer key of the
recorded runs applies, and nothing a stranger names is ever fetched. `demo-repos/` holds cloned private
repositories and is never in the image.

**Version 2 takes a public GitHub repository as the lead** (item C1). Then the server fetches code a
stranger chose, and these limits hold:

- **Only `https://github.com/<owner>/<repo>`**, checked by pattern. No other host, no other scheme, no
  redirect followed elsewhere, so a lead cannot make the server fetch an internal address.
- **Size before the clone:** the repository's size from GitHub's public API; over 50 MB is refused.
- **A shallow clone of one branch:** `git clone --depth 1 --single-branch --no-tags`, no submodules,
  no LFS, `GIT_TERMINAL_PROMPT=0`, `core.symlinks=false`, `protocol.file.allow=never`, 60 seconds at most.
- **Into a fixed-size scratch disk** (a tmpfs of 256 MB per run), so a repository that lies about its
  size cannot fill the machine. The scan skips files over 1 MB and stops after 20,000 files.
- **Never run their code.** No install, no build, no script, no hook, no test; the scanner parses text,
  as it does now ("Don't run or install anything from the repos we scan"). Values in `.env` files are
  never read; names come from `.env.example` only, as now.
- **Their text is data.** File contents reach the model only as frontier entries and quoted evidence,
  and the model's only power is to choose among entries. Text shown on the page is escaped.
- **Time and count:** one run per visitor at a time, two runs on the machine at once, twelve moves and
  ten minutes per run. A run's folder and store are deleted when it ends, or an hour after it was last
  touched.

A run's store is its own, in the run's scratch folder. The committed store stays as it is, read-only,
and no run writes to it. Nothing is kept after a run, so the hosted version still needs no volume.

## What is left out

- The search for answers to open questions (the agent reading files and proposing a quote for code to
  check). The hosted run is "leads only": it leaves the questions open and lists them as places nobody
  has looked. Adding it means two more tools, `search` and `record`, run and checked on the server.
- A domain as the lead. The recorded afterflow run uses DNS reads saved on 8 December; a hosted run
  needs public DNS and published IP ranges first (item B3).
- Keeping or sharing a run. The journal holds no key and could be offered as a download later.

## Decisions for Alex

1. Build it, or keep the hosted version read-only for the deadline.
2. Anthropic only, with `claude-opus-5-5`, or Mistral first, or both.
3. Version 1 only (the fixtures as leads), or version 2 as well (public GitHub repositories).
