#!/bin/sh
# The hosted version, in one container (Dockerfile): the committed store, read-only, open to anyone.
#
#   relate serve   Neo4j's HTTP Query API on the store, on loopback only, no password: every write
#                  fails, because a store loaded into :memory: from a .rl file is read-only.
#   serve.py       The two pages, on $PORT, and the Query API forwarded to relate (serve.py --relate).
#
# The limits below are for a public endpoint. A statement runs at most 10 s, however much it asks for;
# a query's working memory is capped at 192 MB and a single value at 32 MB. One limit is missing: in
# Relate 1.5.0 the expansion of a variable-length path is not counted against the working memory, and
# `MATCH p=(a)-[*1..4]-(b) RETURN count(p)` grows past 4 GB before its timeout. So relate runs with the
# highest OOM score, to be the process the kernel kills when memory runs out, and this script starts it
# again a second later. The pages are served by another process and stay up.
#
# Not --safe: it refuses every `MATCH ... RETURN` without a LIMIT, a rule for agents that would refuse
# most of what a person types, and the limits above already bound what a statement can cost.
set -eu
cd "$(dirname "$0")/.."

# Started as root (Dockerfile): give the investigations folder on the volume to the app user, then run as it.
if [ "$(id -u)" = 0 ]; then
  if [ -n "${DATA:-}" ]; then mkdir -p "$DATA" && chown -R 10001:10001 "$DATA"; fi
  export HOME=/
  exec setpriv --reuid=10001 --regid=10001 --clear-groups -- sh "$0" "$@"
fi

PORT="${PORT:-8080}"
RELATE_PORT="${RELATE_PORT:-7474}"
PYTHON="${PYTHON:-/opt/venv/bin/python}"

relate_forever() {
  while :; do
    status=0
    sh -c 'echo 1000 > /proc/self/oom_score_adj 2>/dev/null || true; exec "$@"' relate \
      relate serve --database :memory: --load ./stack.rl \
        --host 127.0.0.1 --http "$RELATE_PORT" --auth none --origin '*' \
        --query-timeout-secs 10 --query-timeout-max-secs 10 \
        --concurrent-logical-workspace-limit 192mb --expression-memory-limit 32mb \
        --max-traversal-depth 10 --max-connections 32 --max-open-transactions 16 \
        --tx-idle-timeout-secs 30 --header-deadline-secs 10 --body-deadline-secs 10 \
      || status=$?
    echo "start.sh: relate stopped (exit $status); starting it again in 1 s" >&2
    sleep 1
  done
}

relate_forever &
exec "$PYTHON" serve.py --store stack.rl --host 0.0.0.0 --port "$PORT" --relate "http://127.0.0.1:$RELATE_PORT" ${DATA:+--data "$DATA"}
