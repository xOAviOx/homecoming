# AGENTS.md — read this before working in this repository

Homecoming finds bug fixes that Linux distributions carry as patch files but never sent to
the original ("upstream") project. It groups equivalent patches across Debian, Fedora, Alpine
and Gentoo, tests each against upstream's latest code, and ranks what upstream is missing.
Start with `docs/VISION.md` for why this matters, then `docs/ARCHITECTURE.md` for how it works.

## Rules that never bend

1. **Never send anything anywhere on the project's behalf.** No pull requests, no emails, no
   pushes, no comments. `homecoming draft` writes files for a person to review and submit.
   If a change would make Homecoming able to act upstream on its own, it is wrong.
2. **The project list is curated by people.** `projects.toml` is reviewed one entry at a time.
   A wrong name mapping poisons every result for that project. Never bulk-add projects.
3. **No AI in the pipeline.** Parsing, grouping, verification and ranking are deterministic
   code. Do not add model calls, "smart summaries" or generated text to any stage. (Using AI
   tools to *develop* Homecoming is fine; shipping them *inside* Homecoming is not.)
4. **Be a polite guest.** Repology: at most one request per second (the code sleeps 1.2 s) and
   a User-Agent naming a repository with an issue tracker. Distro hosts: fetch on a weekly
   cadence, shallow and sparse; never hammer. See `docs/DATA_SOURCES.md`.
5. **Credit travels with the patch.** Author names from patch headers are kept, shown and put
   into draft `Co-authored-by:` trailers. Every page says patches belong to their authors.
6. **Zero cost.** One SQLite file, one static site, public CI runners, no servers, no paid
   services. The database and caches are disposable: everything is rebuildable from the
   sources in `docs/DATA_SOURCES.md`.

## How to work here

```sh
uv sync                      # set up the environment (Python 3.12+, uv)
uv run pytest                # tests — they never touch the network
uv run ruff format .         # then
uv run ruff check .          # both before you commit; line length 100
```

Useful commands against real data (slow, network):

```sh
uv run homecoming run -p zlib        # the whole pipeline for one project
uv run homecoming top                # the ranked list in the terminal
uv run homecoming stats              # what the database holds, incl. errors
uv run homecoming publish            # static site in ./site
```

Every stage is a separate command (`resolve`, `collect`, `normalize`, `group`, `verify`,
`rank`, `publish`) and is safe to rerun: unchanged packages are skipped, derived data is
recomputed when its input changed. Do not hand-edit `data/homecoming.sqlite`; change the code
or `projects.toml` and rerun. If the schema mismatches, delete the file and rerun
`homecoming run` — it is a cache, not a record.

Tests use small local git repositories (`tests/conftest.py:build_repo`) and a mock HTTP
transport. Never make a unit test hit a real distro host or Repology.

## The map

| Path | What it is |
| --- | --- |
| `projects.toml` | The curated list: Repology name, upstream git URL, optional `subdir`, `packages`/`exclude` fixes |
| `src/homecoming/config.py` | Settings from env, loads and validates `projects.toml` |
| `src/homecoming/context.py` | `Context`: settings + DB connection + shared HTTP client, one per run |
| `src/homecoming/db.py` | Schema (one SQLite file), `PROJECT_PATCHES` query tail, run journal |
| `src/homecoming/distros.py` | The four distros and their *families* (ranking counts families) |
| `src/homecoming/resolve.py` | Stage 1: Repology → package names per distro |
| `src/homecoming/collectors/` | Stage 2 adapters: `debian.py` (index+tarball), `fedora.py` (repo per package), `monorepo.py` (Alpine, Gentoo) |
| `src/homecoming/collect.py` | Stage 2 driver: revision check, store raw patches, per-package errors |
| `src/homecoming/patchparse.py` | Stage 3 parser: diffs, DEP-3 headers, fingerprints |
| `src/homecoming/normalize.py` | Stage 3 driver |
| `src/homecoming/grouping.py` | Stage 4: union-find over fingerprint similarity |
| `src/homecoming/verify.py` | Stage 5: `git apply --check` forward and reverse against upstream HEAD |
| `src/homecoming/rank.py` | Stage 6: families, score, reasons |
| `src/homecoming/report.py` | Read-only views over the DB, shared by CLI and site |
| `src/homecoming/site.py`, `templates/` | Stage 7: static site + `data.json` |
| `src/homecoming/draft.py` | Write a draft contribution; writes files, nothing else |
| `src/homecoming/cli.py` | Every command above, via typer |

## Recipes

**Add a project**: append one `[[project]]` to `projects.toml` (name must be the Repology
project name; upstream must be a reachable git URL), then `homecoming run -p <name>` and read
the resolve line: if a distro shows `-` or a wrong package, fix it with `packages`/`exclude`
on that entry. Check `homecoming stats` for errors before calling it done.

**Add a distro**: write a collector with `distro`, `prepare`, `revision`, `collect` (see
`collectors/base.py`), register it in `collectors/__init__.py` and `distros.py`, add the
Repology repo key, extend `tests/` with a local-repo test. Only add distros from a new
*family* if you want their evidence to count double; same-family derivatives (Ubuntu) add
packages, not signal.

**Change the schema**: bump `SCHEMA_VERSION` in `db.py`, update `SCHEMA`, and note in
`docs/DECISIONS.md` why. The migration story is "delete and rebuild" — by design.

## Documentation

| File | What it covers |
| --- | --- |
| `docs/VISION.md` | Why the project exists, who it serves, what it will not do |
| `docs/ARCHITECTURE.md` | The pipeline, the data model, fingerprints, grouping, verification, ranking |
| `docs/DATA_SOURCES.md` | Where each distro's patches come from, verified URLs and quirks, politeness rules |
| `docs/DECISIONS.md` | Decisions already made, with reasons — read before reopening a question |
| `docs/ROADMAP.md` | What is done, what is next, the GSoC 2027 timeline |
| `docs/STATUS.md` | What works today, real numbers from the latest full run, known gaps |
