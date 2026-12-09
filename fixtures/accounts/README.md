# Constructed account reads

**Constructed examples.** These files have the shape of saved account reads (see `account/snapshots/`
for real ones), but no such account, zone, app or project exists and nothing here was read from a
provider. Each file carries `"constructed": true`, and every piece of evidence it produces in a store
says "constructed for the Praxanto example; no such account exists".

They exist so that a clone, with no network and no key, can run every kind of move the lead makes:
`read-zone` and `read-account` here, `scan-repo` and `find-app` on the repositories under
`fixtures/reference-stack/`, `resolve-host` on the real DNS reads under `resolve/reads/`.

No scan folds them in; only `python -m lead` does, when a run follows them. What they hold, and what a
run from `praxanto.example` should find, is in `fixtures/reference-stack/SPEC.md` under "Constructed reads".
