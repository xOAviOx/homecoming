# Homecoming

[![update](https://github.com/xOAviOx/homecoming/actions/workflows/update.yml/badge.svg)](https://github.com/xOAviOx/homecoming/actions/workflows/update.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

Linux distributions fix bugs in the software they package. Many of those fixes live and die as
patch files inside the distribution — never sent to the original ("upstream") project — so
every other distribution, and every user building from source, keeps the bug.

Homecoming finds those fixes and helps bring them home.

## How it works

1. **Collect** the patch sets that Debian, Fedora, Alpine and Gentoo carry for a curated
   list of 40 C projects — from distro indexes, per-package repositories and monorepos,
   politely and incrementally.
2. **Group** patches that make the same change, even when filenames, line numbers, context,
   file paths and whitespace all differ.
3. **Verify** every patch against the upstream project's latest code: a patch that applies
   forward is missing upstream; one that only applies in reverse is already there.
4. **Rank** the groups. The strongest signal: several *unrelated* distributions carrying the
   same change, each written on their own. Every point of the score is printed with its
   reason.
5. **Hand over.** Publish the list as a static site and `data.json`, and prepare a draft
   contribution crediting the original authors. A person reviews and submits it — Homecoming
   itself never opens a pull request, sends mail or pushes a branch.

## What that finds

From the first full run (December 2026), three of the eleven changes carried by two or more
unrelated distributions:

| Score | Change | Carried by | Against upstream HEAD |
| --- | --- | --- | --- |
| 105 | Enable the gxvalid and otvalid table validation modules (freetype) | Alpine, Debian, Fedora | Missing — applies cleanly |
| 101 | `userauth.c`: username_len bounds checking (libssh2) | Alpine, Debian, Fedora, Gentoo | Needs review |
| 65 | Fix use-after-free in direct pattern match cache (libxslt) | Alpine, Gentoo | Missing — applies cleanly |

Three distributions each ship a patch that enables the freetype validator modules under a
different filename; Debian's copy is by Paul Wise and marked `Forwarded: not-needed`; the
change still applies cleanly to upstream's latest code. That is the kind of finding
Homecoming exists for. Full numbers and known gaps: [docs/STATUS.md](docs/STATUS.md).

## Quick start

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/) and git.

```sh
uv sync
uv run homecoming run                    # the whole pipeline (~20 min cold, minutes warm)
uv run homecoming top --min-families 2   # the cross-distribution candidates
uv run homecoming publish                # static site in ./site
```

Every stage is its own command, safe to rerun, and skips what has not changed:

| Command | What it does |
| --- | --- |
| `homecoming run` | resolve → collect → normalize → group → verify → rank |
| `homecoming top` | the ranked list in the terminal |
| `homecoming show <project> <key>` | one group: who carries it, and why it scored what it did |
| `homecoming stats` | what the database holds, including collection errors |
| `homecoming draft <project> <key>` | write a draft contribution (PR text + patch) for review |
| `homecoming publish` | the static site and `data.json` |

## Ground rules

- **Homecoming never sends anything.** `draft` writes files to disk; a person reads, tests
  and submits them.
- **No AI in the pipeline.** Parsing, grouping, verification and ranking are deterministic
  and explainable — every score comes with its reasons.
- **Credit travels with the patch.** Authors from patch headers are kept, shown, and put
  into draft `Co-authored-by:` trailers. Patches keep the license of the project they
  change.
- **Be a polite guest.** Repology is queried at most once per second with a User-Agent
  naming this repository; distro hosts are fetched shallow and sparse, on a weekly cadence.
  The rules and every verified endpoint quirk are documented in
  [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).

## Documentation

| File | What it covers |
| --- | --- |
| [AGENTS.md](AGENTS.md) | Rules and workflow for AI coding agents (and people) working in this repo |
| [docs/VISION.md](docs/VISION.md) | Why the project exists, who it serves, what it will not do |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | The pipeline, the data model, fingerprints, grouping, verification, ranking |
| [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) | Where each distribution's patches come from; verified quirks; politeness rules |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decisions already made, with reasons |
| [docs/ROADMAP.md](docs/ROADMAP.md) | What is done, what is next |
| [docs/STATUS.md](docs/STATUS.md) | What works today, real numbers from the latest run, known gaps |

## Contributing

Read [AGENTS.md](AGENTS.md) first — it covers the rules that never bend and how to work in
the repository. The project list (`projects.toml`) is curated by hand: a wrong name mapping
poisons every result for a project, so additions are reviewed one entry at a time. Tests run
offline against local fixture repositories: `uv run pytest`.

## License

Apache-2.0. Homecoming shows patches; it does not own them — every patch belongs to its
author and keeps the license of the project it changes.
