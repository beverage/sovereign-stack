# Plan: one page that judges can build their own graphs on, locally and hosted

Alex chose the "Friday morning line" on 9 December 2026 at about 16:00 Paris. He reordered it the same
afternoon. Features freeze on Friday 11 December in the morning, Paris time. The rest of Friday goes to
the video and the Devpost submission, which is due at 18:00 PST (Saturday 03:00 Paris).

This plan replaces the browser-side design in `docs/LIVE-RUNS.md`, and it takes in C1 (leads from a
GitHub owner or a repository URL).

## 1. The idea

**One page, with three ways to drive it:**

- **Follow:** click an entry on the frontier, and code makes that one checked move. Needs no key.
- **Let the agent choose:** a Mistral model picks the moves, within a budget. Needs a key.
- **Ask:** questions in plain language. Needs a key. This comes after the line (section 5).

Exploring the two views and querying in Cypher need no key, as today.

**The same page runs in two places:**

| | Locally, from a clone | Hosted |
|---|---|---|
| Who | One judge, on their own machine | Anyone who signs in with GitHub |
| Keys | The judge's own, from their shell: `MISTRAL_API_KEY`; optionally `CLOUDFLARE_API_TOKEN` and `GITHUB_TOKEN` | Ours for the model (a Fly secret, with caps). The judge's own Cloudflare token, pasted in a form, if they want |
| Discovery | Every kind of move | Every kind of move |
| Accounts | None | Only to keep visitors' graphs apart |

**The local run matters most.** The rules grade "how easily judges can follow the instructions, run the
project, and explore it". They also say judges supply their own keys, and that setup instructions must
name the provider, the model and where the key goes. The hosted site is the demo link. If the hosted part
slips, the site stays read-only and the video shows the agent working, which the rules accept.

**The order follows from that.** Part A serves both places and comes first. Part B is hosted only and
comes last.

## 2. What carries over unchanged

- **The public page and the Query API on the committed store.** Same address, same limits, no sign-in.
- **The moves.** Code does every read and every check. The judge, or the agent, only chooses among
  them. They are the moves `lead` already makes (`lead/README.md`). Nothing a judge names is ever run.
- **What the page promises.** Evidence on every edge. Constructed examples carry their label. Nothing is
  labelled sovereign.
- **The command line.** `python -m lead` and `serve.py --store` behave as they do today. Everything new
  is opt-in.

## 3. How it is built

- **Standard library only for the server**, as `serve.py` already is:
  - sign-in is two HTTPS calls to GitHub;
  - sessions are an HMAC-signed cookie;
  - storage is `sqlite3`;
  - unpacking uses `tarfile` with its `data` filter (Python 3.12).
  - The Mistral API is one HTTPS call per turn. A client library is optional.
- **One mode switch: `serve.py --data DIR`** turns on investigations.
  - Locally, with no GitHub sign-in configured and listening on 127.0.0.1, there is one user and no
    sign-in. `DIR` defaults to `investigations/`, which is git-ignored.
  - Hosted, sign-in is required.
  - Both run the same code.
- **An investigation lives in `DIR/<id>/`** (`investigations.py`, built in A1):
  - `meta.json`: who started it, from which lead, and when;
  - `<lead>.live/`: its Relate store, named after its lead so the page says what it reads from;
  - `journal.jsonl`: its journal;
  - `repos/`: the repositories it downloaded;
  - `reads/accounts/` and `reads/dns/`: its account and public DNS reads.
  - Hosted, `DIR` is the volume. `DIR/app.sqlite`, beside the investigations' folders, holds the users
    (B3); sessions are held in memory only. An investigation's owner stays in its `meta.json`.
- **`lead` learns about places.** Today `on_disk()`, `saved_reads()` and `resolve.saved()` read fixed
  folders under the repository. They take a `World` instead: the folders to find repositories in and the
  folders to read saved reads from. The default `World` is today's folders, so the command line is
  unchanged.
  - An investigation's `World` is its own `repos/` and `reads/`, plus `fixtures/`.
  - **It never includes `account/snapshots/` or `demo-repos/`.** Those hold Alex's real account reads
    and cloned private repositories.
- **Each move records who chose it.** A journal entry gains `chosen_by`: `click`, or `agent:<model>`.
  The moves are nodes in the graph, so "who decided to look there" becomes part of the trail.
- **The page needs no rewrite.** The template already fetches `blast.json` and `map.json` relative to
  its own address, so serving it at `/i/<id>/` points it at that investigation's data.
- **The hosted image needs more of the repository.** `.dockerignore` adds `lead/`, `scan/`,
  `resolve/*.py`, `account/*.py`, `memory/` and `fixtures/`. It still leaves out `account/snapshots/` and
  `demo-repos/`.

| Route | What it does |
|---|---|
| `GET /` | As now: the committed store. Gains a "Build your own" link. |
| `GET /me` | Your investigations, and a form to start one |
| `POST /i` | Start an investigation from a lead |
| `GET /i/<id>/`, `/i/<id>/blast.json`, `/i/<id>/map.json` | The page and its data for one investigation |
| `GET /i/<id>/frontier.json`, `POST /i/<id>/follow` | The frontier; make one move |
| `POST /i/<id>/agent`, `POST /i/<id>/agent/stop` | Start or stop the agent on this investigation |
| `POST /i/<id>/cloudflare` | Read named zones with a pasted token (hosted) |
| `GET /auth/github`, `GET /auth/github/callback`, `POST /auth/signout`, `POST /me/delete` | Hosted only |

## 4. The steps, in order

Each step can ship on its own. The hours are estimates. Part A comes to about 14.5 hours, and Part B to
about 7.

### Part A: both places

#### A1. Investigations in their own folders (3 h)

- Build `World`, `serve.py --data`, `POST /i`, and one `Feed` per investigation.
- The demo button starts from the lead `host praxanto.example`, as the recorded run
  `runs/praxanto-domain.md` does. That run uses every kind of move, and its 11 moves reach the whole
  answer key. Its Cloudflare, Fly and Vercel reads are the constructed ones in `fixtures/accounts/`. Its
  two DNS reads are real public reads, saved under `resolve/reads/`, so the demo's `World` includes those
  two files as well.
- **Done when** a local run starts the demo from the page, and nothing in `account/snapshots/` or
  `demo-repos/` can reach the investigation. A test checks the second part.
- **Built on 9 December.** `uv run python serve.py --data` serves `/me`, which starts the Praxanto or
  Flanova demo and lists and deletes investigations. Each is served at `/i/<id>/`. A form is accepted
  only from the server's own pages, and `--data` is refused on a public address until B3.
  `tests/test_investigations.py` checks four things:
  - the `World` never reaches `account/snapshots/` or `demo-repos/`;
  - an investigation is seen only by its owner;
  - the limit on investigations is enforced;
  - following the recorded run's 11 moves one by one gives the same graph as its replay.

#### A2. Public GitHub repositories and live DNS as leads (3.5 h)

- **A new lead kind, `github`:** `owner/repo`, or `owner`.
- **Only `github.com/<owner>/<repo>`**, checked against a pattern.
- **Scanning a repository downloads it, and runs nothing.** In order:
  1. The repository's size comes from the API first. Over 50 MB is refused.
  2. `GET /repos/{owner}/{repo}/tarball`. Locally it uses `GITHUB_TOKEN` if it is set; hosted it uses the
     judge's sign-in token.
  3. It unpacks into the investigation's `repos/`:
     - with `tarfile`'s `data` filter, which refuses links, absolute paths and `..`;
     - files over 1 MB are skipped;
     - it stops at 20,000 files or 256 MB;
     - it gives up after 60 seconds.
  4. Nothing in it is installed, built or run. Its text is data.
- **An owner lead** lists the owner's public repositories:
  - not forks or archived ones;
  - the 20 most recently pushed;
  - each becomes a frontier entry, `repo:<owner>/<name>`, downloaded only when followed.
- `find-app` looks through the repositories the investigation has downloaded.
- **`resolve-host` makes a live public DNS read** and saves it into the investigation's `reads/`, where
  today it folds in a saved one. That makes a bare domain a working lead.
- **Without the GitHub API's limit lifted** (no token), a judge gets 60 calls an hour. The page says so.
- **This step can go to its own session** once A1's `World` is in.
- **Done when** a public owner with several services can be grown one repository at a time, from the
  command line and from the page.

#### A3. Follow (3 h)

- The side panel gains the frontier. Each entry shows its why, its evidence and a "Follow" button.
- `POST /i/<id>/follow` calls `lead.follow`, one move at a time per investigation.
- The existing poll redraws the views. The moves list already comes with the data.
- The panel's design follows `docs/plans/shared-shell.md`.
- **Done when** clicking the 11 moves of `runs/praxanto-domain.jsonl` gives the same store as
  `lead replay` of that journal, and `compare.py` gives the same counts (6 of 6 repositories, 18 of 18
  services reached, and so on). `find-app` will search fewer repositories than the recorded run did,
  because `demo-repos/` is not in the `World`. The repositories it finds are the same: all six are under
  `fixtures/`.
- **Built on 9 December.**
  - The panel's section "Next moves" lists the moves code can make, each with its why, its first two
    pieces of evidence and a Follow button. "Open questions" is folded under it.
  - `GET /i/<id>/frontier.json` sends the frontier without command lines.
  - `POST /i/<id>/follow` is refused with 409 while another move is being made, and for anything not on
    the frontier. A move holds every read of the store while it rebuilds it, then tells both views to read
    it again at once.
  - After a move, the keyboard goes to the next Follow button, so Enter follows the frontier's top choice.
  - Clicking the 11 moves in the browser gave the recorded order: 246 nodes and 376 relationships, as the
    replay gives. `compare.py` printed the recorded rows: 6 of 6 repositories, 18 of 18, 89 of 89, and the
    same 25 the key does not have.
  - `tests/test_follow.py` makes the same 11 moves over HTTP, and checks the refusals.
  - **The Flanova demo stops after one move.** Its web app calls its API at a Scaleway address, and no
    move follows Scaleway yet. Its card on `/me` says so.
- **A2 joined to the page, 9 December** (A2 was built in its own session and merged):
  - `/me` has a form to start from a GitHub owner or repository, or a domain. A name is checked before
    anything is asked, and a refused one is shown again with the reason.
  - Follow passes a GitHub token to the download: on this machine, `GITHUB_TOKEN` from the shell that
    started `serve.py`; hosted, the one sign-in gives (B3). `/me` says which limit applies.
  - A repository on GitHub shows as "Download and scan". A failed download or DNS read is answered with
    502 and adds nothing to the graph.
  - Entries the graph names that no move can follow yet, such as a zone without a Cloudflare read, are
    listed under the moves with their reason.
  - Checked live:
    - `beverage` put 17 of its repositories on the frontier;
    - following `beverage/sovereign-stack` downloaded commit 6438a177d543 (209 files) and grew the graph
      to 317 nodes;
    - `beverage.me` was read from public DNS: fronted by Cloudflare.

#### A4. The agent, on Mistral (3.5 h)

- **A loop on the server, never in the browser,** so a key never reaches a page.
- **It has four tools and no shell:**
  - `frontier()`;
  - `follow(entry_id)`, which refuses an id that is not on the frontier;
  - `trail(name)`;
  - `read_cypher(statement)`, read-only, under the Query API's limits.
- **Text from scanned repositories reaches the model only as frontier entries and quoted evidence.** The
  worst it can do is choose a poor entry, within the budget.
- **The budget:** 12 moves at most. Each turn's reasoning line and token count are shown beside the move
  it chose.
- **The same loop runs from the command line:** `python -m lead auto --budget 12 --store …`. That is the
  agent the setup instructions name: provider Mistral, the model, and `MISTRAL_API_KEY` in the shell.
- **The model:** a Mistral model with function calling. It is chosen after a test against the Praxanto
  domain run, and the README names it.
- **Hosted, it runs on our key, with caps:**
  - signed-in users only;
  - 3 runs per user per day;
  - a daily cap for the whole site;
  - `AGENT=off` turns it off.
- **Done when** the agent, started from the demo, reaches the whole answer key within 12 moves, or the
  page shows honestly where it stopped and why.
- **Built on 9 December, against stand-ins (no key yet):**
  - `lead/agent.py` holds the loop, its four tools and the Mistral client (standard library, the format
    in Mistral's docs as read on 9 December). `follow` takes a one-sentence reason as well as the id.
  - The loop stops at 12 moves, at 36 model calls (a look costs a call), when the frontier is empty,
    when the model answers without a tool call, when Stop is clicked, or when Mistral refuses
    (401, 429), each said in words.
  - `read_cypher` opens the store read-only, with Relate's statement timeout of 5 seconds, 50 rows and
    8,000 characters, and refuses `CALL`, `LOAD CSV` and `USE`.
  - Each move records `chosen_by` in the journal and on the Move node: the model, its reason and the
    tokens of that turn; a click on Follow records a person. The trail in both views says who chose
    each move. The key is never written.
  - `python -m lead auto --store … [--budget 12] [--model …]`, and `--stand-in <journal>` to try the loop
    without a key: it replays a recorded run's moves in order and says it is not a model.
  - The page: "Let the agent choose" above the moves, Stop while it runs, and "The agent's choices":
    each move with its reason and tokens, and each look. Follow and Delete are refused while it runs.
    With no key the button is replaced by why. `serve.py --agent-stand-in <journal>` (this machine
    only) runs the page with the stand-in.
  - Hosted caps, kept in memory until B4: 3 runs per person per day, `AGENT_DAILY` for the whole site
    (default 50), `AGENT=off`. A run on the visitor's own Mistral key (10 December, `simulated-providers.md`)
    is not counted; `BRING_KEY=off` stops the server taking one.
  - `tests/test_agent.py` (9 tests): the stand-in grows the recorded graph; a misbehaving model is
    refused a write, a slow query, a procedure, an unknown tool, unreadable arguments and an id not on
    the frontier; the budget, the call limit and Stop; a fake Mistral server checks the request and
    the tool result against the documented shape; the page's routes over HTTP.
  - Checked in the browser with the stand-in: 11 moves, the views redrawn as it went, and "Stopped:
    nothing is left on the frontier to follow."
  - **Still to do with a key:** the first run against Mistral, to choose the model (default
    `mistral-medium-latest`) and see whether it reaches the answer key within 12 moves.

#### A5. Cloudflare as a move (1.5 h)

- `account.cloudflare.collect(zones, token=...)` takes the token as an argument. The command line still
  reads `CLOUDFLARE_API_TOKEN`.
- An account read saves its snapshot into the investigation's `reads/`, and the zone appears on the
  frontier as `read-zone`.
- Locally, the page reads with the token from the shell.
- **Done when** a read of one of Alex's own zones, with a read-only token, shows on the map of an
  investigation.

### Part B: hosted only

#### B1. The address (0.5 h)

- **Alex:** in the `beverage.me` zone on Cloudflare, add a CNAME `stack` → `sovereign-stack.fly.dev`,
  **DNS only**.
- **Then, on Alex's go:** `fly certs add stack.beverage.me`.
- `sovereign-stack.fly.dev` keeps answering.
- **Done when** `https://stack.beverage.me` serves the page.

#### B2. The volume (1 h)

- **On Alex's go:** `fly volumes create data --region cdg --size 1`.
- `fly.toml` gains `[mounts]` and moves to 2 GB of memory.
- To check: that a machine with a volume can still suspend. If it can't, use `auto_stop_machines = "stop"`.
- **`.dockerignore` must let in `lead/`, `resolve/`, `memory/`, `connectors/` and `fixtures/`.** It is an
  allowlist of top-level files and `seed/`, so the image as it stands has none of the packages Follow
  and the agent need.
- **Done when** a restart keeps `app.sqlite` and the investigations.

#### B3. Sign in with GitHub (3 h)

- **Alex:** create two GitHub OAuth Apps:
  - for development, with the callback `http://localhost:8765/auth/github/callback`;
  - for the hosted version, with the callback `https://stack.beverage.me/auth/github/callback`.
- **The request asks for no scopes.**
- **Kept:** GitHub's numeric id, the login, and when the user was first and last seen. No email address.
- **The GitHub token** is held in memory only, for the session. It is never written to disk.
- The pages show a privacy note: what is kept, where (Fly, Paris), for how long, and a delete button.
- **Done when** a user can sign in, see `/me`, sign out, and delete everything they made.
- **Built on 9 December, against a stand-in for GitHub** (`tests/github_standin.py`). Nothing was asked of
  github.com: the OAuth Apps do not exist yet.
  - `users.py` holds the flow, the sessions and the store. `GET /auth/github` sends the browser to GitHub
    with the client id, the callback address and a random `state`, and no `scope`. The `state` is also put
    in a signed cookie that only `/auth/github/...` receives, for 10 minutes. The callback checks it before
    anything is asked of GitHub, then exchanges the code and asks `GET /user` for the id and the login.
  - `DIR/app.sqlite` has one table, `users`: `github_id`, `login`, `first_seen`, `last_seen` (written at
    most once an hour). It is inside `DIR`, the volume, so that it survives a restart.
  - Sessions are in memory only, with the token. The cookie holds a random id signed with HMAC-SHA256 under
    `SESSION_KEY`; it is `HttpOnly`, `SameSite=Lax`, and `Secure` behind Fly's HTTPS. A session lasts 24
    hours, until sign-out, or until a restart, which signs everyone out.
  - An investigation's owner is `github:<id>`, which stays when a login is renamed.
  - One who is not signed in sees `/` and `/me` with "Sign in with GitHub"; every POST that would start,
    follow or delete is answered 401, with words.
  - `/privacy` says what is kept, where, for how long and that the token lives only in memory. Signed in,
    it has the button that deletes every investigation of the account, its row and all its sessions
    (`POST /me/delete`, behind a tick box). Every POST still goes through `from_here()`.
  - **On a public address `--data` needs all three of `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` and
    `SESSION_KEY`** (at least 32 characters), and `--url` (or `PUBLIC_URL`): the address the OAuth App's
    callback is on. A visit under another name (`sovereign-stack.fly.dev`, or `127.0.0.1` locally) is sent
    there before sign-in, so the cookies land where the callback reads them.
  - On 127.0.0.1 without the three, nothing changed: one person, `local`, and `GITHUB_TOKEN` from the shell.
  - `tests/test_users.py` makes the plan's test over HTTP, against the stand-in. A second account gets 404
    for every address of the first one's investigation. It also checks the state, forged cookies, the
    401s, the cookie flags, and that no token is in any file of `DIR`, in `app.sqlite`, in what the server
    printed or in a cookie. One case runs `serve.py` as a process and restarts it.
  - To try it by hand with no OAuth App: `.claude/launch.json` has `github-standin` and
    `investigations-signin-standin` (port 8771).
  - **For Alex: how long to keep what judges make.** The privacy page says "until you delete it". If
    hosted investigations and rows are to be deleted at a date (section 7 proposes the end of judging),
    the page must say so before the site opens, and something must do the deleting.

#### B4. Each user's own investigations, and the caps (1.5 h)

- At most 5 investigations per user. An investigation is seen only by its owner.
- On the machine: two moves at once, and 30 an hour per user.
- The agent's caps from A4.
- **Fly secrets, set by Alex:** `MISTRAL_API_KEY`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`,
  `SESSION_KEY`.
- **Done when** two users each grow a graph, neither can open the other's, and a third agent run in a
  day is refused with a message that says why.

#### B5. The Cloudflare form (1 h)

- **The form:** a password field for the token, and the zone names. The page names the permissions to
  give the token, Zone read and DNS read, and links to where such a token is made.
- The server reads the zones, then drops the token. It is never written to SQLite, a log, the folder or
  a cookie.
- **Done when** a search of the volume and the logs for the token finds nothing.

## 5. Past the line, if time allows, in this order

- **Ask:** questions in plain language. The model writes read-only Cypher, and the answer cites the
  evidence. About 2–3 h.
- **A score against the answer key** on demo investigations, with `compare.py`. About 1.5 h.
- **GitHub deployments and environments**, which tie a repository to its live addresses. Workflow
  secret names. GitHub Actions as a deploy path that runs on Microsoft. About 3 h.
- **The site's own stack as a workspace:** Fly (in Paris), Cloudflare DNS, GitHub sign-in (Microsoft),
  and Mistral, whose API our own graph records as running in part on Microsoft and CoreWeave. About 1 h.
- **Not by Friday:**
  - private repositories (a GitHub App);
  - sharing an investigation;
  - Cypher on an investigation's store (to check first: whether the Python binding enforces the same
    timeouts and memory caps as `relate serve`);
  - an Aura copy of investigations.

## 6. What only Alex can do

- **Now, to test A4:** a Mistral API key, exported as `MISTRAL_API_KEY` in his shell.
- **Before B1 and B3:** the CNAME in Cloudflare, and the two GitHub OAuth Apps, made under
  github.com/settings/developers, "OAuth Apps", "New OAuth App":
  - for development: homepage `http://localhost:8765`, callback `http://localhost:8765/auth/github/callback`;
  - hosted: homepage `https://stack.beverage.me`, callback `https://stack.beverage.me/auth/github/callback`.
  - Neither needs "Enable Device Flow". Each gives a client id, and a client secret made on its page.
  - Locally: `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` and `SESSION_KEY` of the development app in the
    shell, then `uv run python serve.py --data` and open `http://localhost:8765/me`.
- **Before B4:** setting the Fly secrets.
- **For testing A5:** a read-only Cloudflare token on one of his zones, exported in his shell.
- **A go each time** for `fly volumes create`, `fly certs add` and every deploy.
- Each commit and push.

## 7. Open

- **The name of the address.** `stack.beverage.me` unless Alex picks another.
- **When hosted investigations are deleted.** Proposed: at the end of judging. The same question holds for
  the `users` rows in `app.sqlite`. Until it is decided, `/privacy` says "until you delete it" (B3).
- **Whether A2 goes to its own session** as soon as A1 is in.
