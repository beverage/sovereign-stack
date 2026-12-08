#!/bin/sh
# Serve the graph to an agent over MCP, read-only. Relate exposes only read_cypher and get_schema in
# this mode, so the agent cannot write Cypher at all: its only way to change the graph is
# `python -m memory` (and `python -m lead` for a store grown from a lead), which check the evidence first.
#
# With a live store (built by `uv run python -m scan demo-repos/* --store stack.live`) the server
# follows the writer's commits, so a fact the agent records shows up in its next query. Without one it
# serves a copy of the committed snapshot, stack.rl, from memory and holds nothing open.
#
# To serve another store, set RELATE_STORE to its path, relative to the repository root or absolute:
# a store directory (for example runs/praxanto.live, a store an agent grew from one lead) is followed
# live; a .rl file is served as a copy from memory. Unset, the behaviour is the one described above.
cd "$(dirname "$0")/.." || exit 1
RELATE="${RELATE_BIN:-$(command -v relate || echo "$HOME/.local/bin/relate")}"
if [ -n "$RELATE_STORE" ]; then
  if [ -f "$RELATE_STORE/manifest.json" ]; then
    exec "$RELATE" serve --mcp stdio --database "$RELATE_STORE" --read-only=live
  elif [ -f "$RELATE_STORE" ]; then
    exec "$RELATE" serve --mcp stdio --database :memory: --load "$RELATE_STORE"
  fi
  echo "relate-mcp.sh: RELATE_STORE=$RELATE_STORE is neither a store directory nor a .rl file" >&2
  exit 1
fi
if [ -f stack.live/manifest.json ]; then
  exec "$RELATE" serve --mcp stdio --database ./stack.live --read-only=live
fi
exec "$RELATE" serve --mcp stdio --database :memory: --load ./stack.rl
