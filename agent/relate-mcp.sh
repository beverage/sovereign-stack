#!/bin/sh
# Serve the graph to an agent over MCP, read-only. Relate exposes only read_cypher and get_schema in
# this mode, so the agent cannot write Cypher at all: its only way to change the graph is
# `python -m memory`, which checks the evidence first.
#
# With a live store (built by `uv run python -m scan demo-repos/* --store stack.live`) the server
# follows the writer's commits, so a fact the agent records shows up in its next query. Without one it
# serves a copy of the committed snapshot, stack.rl, from memory and holds nothing open.
cd "$(dirname "$0")/.." || exit 1
RELATE="${RELATE_BIN:-$(command -v relate || echo "$HOME/.local/bin/relate")}"
if [ -f stack.live/manifest.json ]; then
  exec "$RELATE" serve --mcp stdio --database ./stack.live --read-only=live
fi
exec "$RELATE" serve --mcp stdio --database :memory: --load ./stack.rl
