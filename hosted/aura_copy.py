"""Copy the store to the hosted Neo4j instance (Aura), for viewing: a dry run unless --push.

    uv run python hosted/aura_copy.py                  # the plan for stack.rl: nothing is sent
    uv run python hosted/aura_copy.py --push           # copy it
    uv run python hosted/aura_copy.py --store <store>  # another store, such as one an agent grew

Relate is the store; Aura only gets a copy, to browse and share. The agent never works on it.

It reads NEO4J_URI, NEO4J_USERNAME and NEO4J_PASSWORD from the environment and never prints them:
every value is masked in what relate prints, and this script names variables, never their values.
NEO4J_DATABASE, if it is not set, is the first label of the host in NEO4J_URI; without it the push
looks for a database called `neo4j`, which the instance does not have, and fails before writing.

What is copied (aura-scope.cypher): every node but packages, and a file only when it reaches a service
or another repository. The whole store draws in the viewer as a ball of packages and imports with the
provider layer lost inside it. The relationship keys keep parallel edges apart: a file can use one
service by two routes, and without `--rel-key USES:via` the two would merge into one.

The push runs from a copy of the store in a temporary folder, so the committed file is never opened.
The dry run plans from that copy alone and does not connect: it proves neither the credentials nor what
the instance holds. A second push merges on the store's keys and deletes nothing on the remote, so
what a rescan removes stays there until it is deleted by hand.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCOPE = HERE / "aura-scope.cypher"
NEEDED = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")
REL_KEYS = ("USES:via", "DECLARES:declared_in", "CALLS:app", "DEPLOYS_TO:evidence", "OFFICE:role", "FRONTED_BY:host")


def host_of(uri: str) -> str:
    return re.split(r"[:/]", re.sub(r"^[A-Za-z0-9+.-]+://", "", uri), maxsplit=1)[0]


def masker(env: dict[str, str]):
    """Replace every credential value, and the host it names, with the variable's name."""
    values = {name: env[name] for name in (*NEEDED, "NEO4J_DATABASE") if env.get(name)}
    values["host of NEO4J_URI"] = host_of(env["NEO4J_URI"])
    order = sorted(values.items(), key=lambda item: len(item[1]), reverse=True)  # the URI before the host in it

    def mask(text: str) -> str:
        for name, value in order:
            text = text.replace(value, f"<{name}>")
        return text
    return mask


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--store", type=Path, default=ROOT / "stack.rl", help="the store to copy (default: stack.rl)")
    ap.add_argument("--push", action="store_true", help="copy it; without this, print the plan and send nothing")
    ap.add_argument("--json", action="store_true", help="print relate's report as JSON")
    args = ap.parse_args()

    missing = [name for name in NEEDED if not os.environ.get(name)]
    if missing:
        sys.exit(f"aura_copy: not set: {', '.join(missing)}. Set them in this shell; they are read, never printed.")
    if not args.store.exists():
        sys.exit(f"aura_copy: {args.store} is not there")
    env = dict(os.environ)
    if not env.get("NEO4J_DATABASE"):
        env["NEO4J_DATABASE"] = host_of(env["NEO4J_URI"]).split(".")[0]
        print("NEO4J_DATABASE is not set: using the first label of the host in NEO4J_URI")
    relate = shutil.which("relate") or str(Path.home() / ".local" / "bin" / "relate")
    mask = masker(env)

    with tempfile.TemporaryDirectory(prefix="aura-copy-") as tmp:
        copy = Path(tmp) / args.store.name
        (shutil.copytree if args.store.is_dir() else shutil.copy2)(args.store, copy)
        command = [relate, "push", "--to", env["NEO4J_URI"], "--database", str(copy), "--query", str(SCOPE)]
        for key in REL_KEYS:
            command += ["--rel-key", key]
        command += [] if args.push else ["--dry-run"]
        command += ["--json"] if args.json else []
        print(("Pushing" if args.push else "Planning (dry run, nothing is sent)") +
              f" {args.store.name}, scoped by {SCOPE.name}, to <NEO4J_URI>", flush=True)
        done = subprocess.run(command, env=env, capture_output=True, text=True)
    sys.stdout.write(mask(done.stdout))
    sys.stderr.write(mask(done.stderr))
    sys.exit(done.returncode)


if __name__ == "__main__":
    main()
