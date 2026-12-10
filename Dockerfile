# syntax=docker/dockerfile:1
# The hosted version: the committed store, read-only, the two pages and Neo4j's Query API on one port.
# Built for Fly (fly.toml); runs anywhere:
#
#   docker build -t sovereign-stack . && docker run --rm -p 8080:8080 sovereign-stack
#
# The store is in the image, not on a volume: an image built from a commit serves that commit's
# stack.rl, beside the pages and queries of the same commit, and holds nothing that a restart or a
# second machine could lose or disagree on. README.md, "The hosted version", says more.

# Relate's command line, pinned. The checksums are from the v1.5.0 release's SHA256SUMS, whose
# signature was checked against the release key that relatedb.ai/install.sh pins. Debian trixie, not
# bookworm: the installer names glibc 2.35 as the floor, but the 1.5.0 Linux binary asks for 2.39.
FROM debian:trixie-slim AS relate
ARG TARGETARCH
ARG RELATE_VERSION=v1.5.0
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && rm -rf /var/lib/apt/lists/*
RUN set -eu; \
    case "$TARGETARCH" in \
      amd64) sum=fc4eec69a6bd1d6ece7a08fb058171d932aeee0ab4c53b6b8be194263a59dd1c ;; \
      arm64) sum=37a104fa1a8e0b2fe5cb92c6e9e3a44631c44afe2edf94f1765888d53493e9d9 ;; \
      *) echo "Relate publishes no Linux build for $TARGETARCH" >&2; exit 1 ;; \
    esac; \
    curl --proto '=https' -sSfL -o /relate \
      "https://github.com/relatedb/relate/releases/download/${RELATE_VERSION}/relate-linux-${TARGETARCH}"; \
    echo "$sum  /relate" | sha256sum -c -; \
    chmod 0755 /relate

FROM python:3.12-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends tini && rm -rf /var/lib/apt/lists/*
COPY --from=relate /relate /usr/local/bin/relate

# The Python side (relate-db) from uv.lock, as the clone-and-run path installs it.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.10.0,source=/uv,target=/usr/local/bin/uv \
    uv sync --frozen --no-dev --no-install-project

# .dockerignore lets in only what the pages read: the Python modules at the top level, the two
# templates, the .toml files, seed/, the store and hosted/. Never demo-repos/, a live store or notes.
COPY . .
# A copy keeps each file's mode from the checkout, and Relate writes its store owner-only (600): readable
# by everyone here, or the app user can open neither the store nor anything else copied in that way.
# Starts as root only to hand the volume (/data, mounted owned by root) to the app user; hosted/start.sh then
# drops to that user before anything else runs.
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app && chmod -R a+rX /app && relate --version

# DO_NOT_TRACK: the usual opt-out from usage reports, for any part of Relate that would send one.
ENV DO_NOT_TRACK=1 PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
ENTRYPOINT ["tini", "-g", "--"]
CMD ["sh", "hosted/start.sh"]
