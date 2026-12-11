# Demo: recording the video

Thursday 10 December 2026, for the Devpost entry (due Friday 11 December, 18:00 PST): the screens, the
takes, the pre-flight, the fallbacks, the figures and the timings for a video of what a judge does, from
a real repository's page to the graph in Neo4j. Every command below was run, and every figure read, on 10 December: the opening against the
committed store, the rest against a workspace grown from a fresh clone with no `relate` command
installed. The script for the room on 8 December is in git history (`a353541:DEMO.md`); `TALK.md` is that
day's talk.

If you read nothing else:

1. **One server shows everything.** The committed store's pages, `/me`, the workspace, the simulated
   providers and Ask all come from `serve.py`. Neo4j runs beside it in Docker.
2. **Start every take from a new workspace and an empty Neo4j.** A workspace is made in one click; the
   Neo4j container is made again with one command.
3. **Cut the waits in the edit.** The run takes about half a minute, an answer about ten seconds.

## Constraints

| | |
|---|---|
| Length | Written for 3:00. The limit is not in any of our sources: check the Devpost page. |
| Judging | Four criteria, 1 to 5, unweighted. Three of the four score the agent and its graph memory. |
| Never say | "Blast radius". "Sovereign" as a verdict. Any alternative vendor. "Nothing is there". |
| Always say | Which lens is on screen. "Constructed" before Praxanto. "Simulated" for its accounts. "Nobody has looked" for a gap. |
| On screen | No key and no secret value is ever shown. The real repository in beats 1 and 2 shows setting names from its `.env.example`, never values. |

## Screens

| Screen | Address | Used in |
|---|---|---|
| **S1** | `http://127.0.0.1:8765/#view=breaks&ws=hackathons&org=Amazon&repo=move-together` | Beats 1 and 2 |
| **W** | `http://127.0.0.1:8765/me`, then the workspace it makes | Beats 3, 4, 5 and the Export click in 7 |
| **T** | A terminal in the repository | Beats 6 and 7 |
| **N** | `http://127.0.0.1:7474/browser/`, Neo4j Browser | Beats 7 and 8 |

S1 carries `ws=`, so it opens on the Hackathons workspace only, not on every workspace together. It reads
`Read from the store stack.rl` at the top right once it has loaded; wait for the bands to finish
animating, about four seconds, before speaking over it.

## Setting up

The server, with the key and the model the video uses (`mistral-large-latest`, as on our hosted copy; a
clone defaults to `mistral-medium-latest`, which works as well):

```bash
read -s MISTRAL_API_KEY && export MISTRAL_API_KEY
```

```bash
export MISTRAL_MODEL=mistral-large-latest && uv run python serve.py --store stack.rl --data
```

Neo4j 5, empty, with no password, for this machine only:

```bash
docker rm -f neo4j-video; docker run -d --name neo4j-video -p 127.0.0.1:7474:7474 -p 127.0.0.1:7687:7687 -e NEO4J_AUTH=none neo4j:5
```

It is ready about ten seconds later. In Neo4j Browser, **Connect** with the password field empty, and
dismiss the two notices it shows the first time.

The two terminal commands, put into the shell's history without running them, so each is `Ctrl-R`, a
word, `Enter`:

```bash
print -s 'rm -rf /tmp/export && unzip -q "$(command ls -t ~/Downloads/praxanto-simulated-*.zip | head -1)" -d /tmp/export && docker cp /tmp/export/*/graph.cypher neo4j-video:/tmp/graph.cypher && docker exec neo4j-video cypher-shell -f /tmp/graph.cypher'
print -s 'uv run python -m lead trail "Amazon" --store "$(command ls -td investigations/*/praxanto.live | head -1)"'
```

| Beat | Search for | Runs |
|---|---|---|
| 6 | `trail` | How the newest workspace knows about Amazon: the files, then the moves that found them |
| 7 | `cypher-shell` | Unzips the newest export from Downloads and loads its `graph.cypher` into Neo4j |

The query for N, in beat 7. It only reads:

```
MATCH (r:Repo), (a:Org {name: 'Amazon'}) MATCH p = shortestPath((r)-[*..8]->(a)) RETURN p
```

It returns 4 paths, 15 nodes, one from each project that reaches Amazon, meeting at Amazon.

## The takes

| Beat | Screen | Do | Wait to cut |
|---|---|---|---|
| 1, 2 | S1 | Nothing: speak over the page | |
| 3 | W | `/me` → **New workspace** under "Praxanto, from its connectors" → **Start the workspace** (key field empty) → **Connect** five times | About 3 s per connector |
| 4 | W | Type `run`, Enter | About 30 s |
| 5 | W | Type `What if Amazon goes dark?`, Enter | About 10 s |
| 6 | T | `Ctrl-R trail`, Enter | |
| 7 | W, T, N | **Activity** at the top of W, open the newest agent entry's Evidence, close; **Export**; then T, `Ctrl-R cypher-shell`, Enter; then N, run the query | About 7 s for the load |
| 8 | N | Nothing | |

## If something fails

It is a recording: fix it and take the beat again.

| What | Do |
|---|---|
| The page says nothing has been read, or S1 shows no bands | Wait: a large store takes a few seconds the first time. Reload if it stays. |
| A connector says it could not connect | The simulated providers are served by `serve.py` to this machine only: open W at `127.0.0.1`, not at another address. |
| `run` does nothing | Check the server's first lines: with no `MISTRAL_API_KEY` in its shell there is no agent, and the panel asks for a key instead. Set the key and restart the server. |
| The run stops early, or reaches fewer than six repositories | Take beat 4 again in a new workspace, or say the number it reached. |
| The answer is slow or wrong | Ask again; on a wrong count, take beat 5 again. |
| Export answers 409 | A move is still being made. Wait for the run to end. |
| The `cypher-shell` command fails on unzip | No export in `~/Downloads`, or the browser saved it elsewhere: unzip it by hand into `/tmp/export`. |
| `cypher-shell` says a constraint or node already exists | Neo4j is not empty: make the container again (above) and connect Browser again. |
| The trail prints nothing | It reads the newest workspace under `investigations/`: make sure the take's workspace is the newest. |

## Pre-flight, before the first take

1. The server is started with the key and `MISTRAL_MODEL` set; its first lines say
   `the agent      Mistral · mistral-large-latest`.
2. S1 shows `10 files reach it · 68 more files import their way to them · 3 open questions on the path`.
3. The Neo4j container is new, Browser is connected, and the notices are dismissed.
4. Old exports are out of `~/Downloads`, or the newest one is this take's.
5. The `print -s` block has been pasted, and `Ctrl-R trail` finds the command (`Ctrl-C` to leave it).
6. Notifications are off, and nothing private is open in another tab of the window being recorded.

## Figures, and where they come from

Read on 10 December. If the store is rebuilt or the fixtures change, read them again before recording.

| Figure | Value | Read with |
|---|---|---|
| Committed store | 5,988 nodes, 18,615 relationships, 24 repositories in four workspaces, 108 questions (106 open) | `relate info --database ./stack.rl` |
| Amazon in `move-together` | 10 files, through Supabase, Gradium, Amazon Bedrock and Qovery AI gateway; 68 more import their way to them; 3 open questions; 5 of the 10 only through a candidate | S1 |
| The run, `mistral-medium-latest`, from a fresh clone | 12 moves in 29 s, 211 to 328 nodes, all six repositories, 112,011 tokens | The workspace's cards; the server's log |
| The run, `mistral-large-latest`, in the hosted image | 12 moves, 211 to 323 nodes, all six repositories, 26,843 tokens | Same |
| "What if Amazon goes dark?" | Four projects: praxanto-assistant (Amazon Bedrock), praxanto-billing (Payflows), praxanto-booking (Supabase), praxanto-web (Matomo Cloud). Both models | The answer |
| The trail | `Amazon is reached from 4 repositories`; the moves from `m0 lead the workspace praxanto, from its connectors` | Beat 6's command |
| The export, Medium run | The store holds 328 nodes; `graph.cypher` holds 314 of them and 470 relationships | The zip's README |
| In Neo4j 5.26 | Loads in 6.6 s; the same counts; the beat 7 query returns 4 paths, 15 nodes | Beat 7 |

## Timings measured

| What | Time |
|---|---|
| A workspace made, five connectors connected | About 20 s of clicks |
| The run, Medium | 29 s |
| The run, Large | Under a minute (the last five moves took 15 s) |
| An answer from Ask, Large | 8 to 11 s on the hosted copy |
| Export | Under a second for this workspace |
| `graph.cypher` into Neo4j with `cypher-shell -f` | 6.6 to 6.7 s |
| `lead trail` | 0.2 s |
| The beat 7 query in Neo4j Browser | 58 ms |

## Questions likely from the judges

1. **What does the agent decide, and what does code decide?** The agent picks which open end of the
   graph to follow next and says why. Code makes every read and every check, and is the only thing that
   writes. The model has four tools and no shell: the frontier, follow one entry, the trail to a name,
   and read-only Cypher.
2. **Are the accounts real?** No. GitHub, Cloudflare and AWS are simulated by the same server, and
   answer the way the real providers do for the constructed Praxanto example; Fly.io and Vercel are
   saved reads. Real accounts work through the readers in `account/`, from the command line.
3. **How is that memory, and why a graph?** Every move is a node, tied to the move it followed and to
   what it found, so "how do you know" is a path from the lead. Open questions sit on the paths they
   affect. A workspace's store is rebuilt from its journal on every move.
4. **Where is Neo4j?** Relate is the store, embedded. Export writes the graph as Cypher that loads into
   an empty Neo4j or Aura database, as in beat 7; a copy of the committed store is kept on Aura for
   browsing (`hosted/aura_copy.py`).
5. **Does it say what is sovereign, or what to move to?** No. It states its lens on screen, names no
   alternative, and keeps what it does not know as open questions.
6. **What is known to be thin?** Provider knowledge is kept by hand, one row per company with its source
   and date. The agent reads no web page yet. A fact from a web page is stored as not checked again;
   only a quote from a scanned file is checked against the file.
