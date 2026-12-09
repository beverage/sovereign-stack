# Starting the scout

The agent is a command-line coding agent opened in this folder (Claude Code today), with one
instruction file: [`agent/stack-scout/SKILL.md`](stack-scout/SKILL.md). The file asks for nothing but
running the commands it names and reading files, so any agent that can do those two things can follow
it. It grows a store from one lead with the `lead` commands ([`lead/README.md`](../lead/README.md)) and
never writes to a store itself.

## The prompt, as it can be read aloud

From a repository:

> Follow agent/stack-scout/SKILL.md. The lead is the repository praxanto-web. Your budget is eight
> moves. Build the store in runs/stage.live with the journal runs/stage.jsonl. Before each move, say
> which frontier entry you chose and why. When you stop, say where nobody has looked.

From a domain, on the constructed example (every kind of move, with no network beyond the model):

> Follow agent/stack-scout/SKILL.md. The lead is the domain praxanto.example. Your budget is twelve
> moves. Build the store in runs/stage.live with the journal runs/stage.jsonl. Before each move, say
> which frontier entry you chose and why. When you stop, say where nobody has looked.

From a domain, on a real project (its reads are saved in `account/snapshots/`; the repository
`par-hack-game` must be cloned into `demo-repos/`, so this one runs on the owner's machine):

> Follow agent/stack-scout/SKILL.md. The lead is the domain afterflow.stream. Your budget is six moves.
> Build the store in runs/stage.live with the journal runs/stage.jsonl. Before each move, say which
> frontier entry you chose and why. When you stop, say where nobody has looked.

Then, of the store it built:

> How do you know about Amazon?

or, after the run from praxanto.example:

> How do you know about praxanto-reminders?

Add "Leads only: leave the questions open." to stop as soon as nothing more can be followed (the
shortest run; the open questions are then listed as places nobody has looked). Without it the agent
also searches the repositories for each open question and records what it did and did not find, which
takes a few minutes more.

`runs/stage.*` is used on stage so that the kept runs (`runs/praxanto*`, `runs/afterflow.*`) and their
records stay as they are. `lead start` refuses a journal that already exists; delete `runs/stage.jsonl`
and `runs/stage.live/` before a second take, or add "start over with --force" to the prompt.

## The same thing without a model

Every move the agent makes is one command, so a run can be driven by hand, and a recorded run can be
rebuilt from its journal:

```bash
uv run python -m lead replay runs/praxanto.jsonl --store runs/praxanto-replay.live
```

```bash
uv run python compare.py runs/praxanto-replay.live --workspace reference-stack --journal runs/praxanto.jsonl
```

## The graph over MCP, for a store the agent grew

`agent/relate-mcp.sh` serves `stack.live` or the committed `stack.rl`, as before. To serve a grown
store instead, set `RELATE_STORE` in the environment the agent is started from:

```bash
export RELATE_STORE=runs/praxanto.live
```

The scout does not need the MCP server: `relate query "<cypher>" --database runs/praxanto.live --read-only`
reads the same store.
