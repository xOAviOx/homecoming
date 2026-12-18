# Status

Updated 2026-12-18, after the first full run over the seed list.

## Works

The whole pipeline runs on real data, end to end, in about 20 minutes cold and a few
minutes warm. Latest full run (`homecoming run` over all 40 projects):

| What | Number |
| --- | --- |
| Projects (curated list) | 40 |
| Distro packages watched | 161 (41 Alpine, 40 Debian, 40 Fedora, 40 Gentoo) |
| Patches collected | 419 |
| Groups of equivalent patches | 382 |
| Candidate fixes missing (or possibly missing) upstream | 159 |
| …of which carried by 2+ unrelated distributions | **11** |
| Groups where upstream already has the change | 67 |

Verification split over the 405 newly checked patches: 70 in-upstream, 151
not-in-upstream (applies cleanly to upstream HEAD), 182 needs-review, 2 no-diff.

The 11 cross-distribution candidates are exactly what the project was built to find, for
example: freetype's gxvalid/otvalid table-validation modules (Alpine + Debian + Fedora,
score 105, applies cleanly), four libssh2 fixes carried by **all four** distros, a libxslt
use-after-free fix (Alpine + Gentoo), and leveldb's big-endian bloom filter test failure
(Debian + Fedora).

The static site publishes from the database and was browser-tested: filters work (the
"2+ distributions" checkbox shows 11 of 382), group pages show every member patch with its
author, links and per-member upstream status, the scoring reasons, and the patch text
itself. `data.json` carries the same data. No console errors.

Incrementality works as designed: a rerun with two changed projects collected 8 packages,
verified only the 22 affected patches, and left everything else untouched.

## Known gaps

- **Debian source format 1.0** (pcre2): patches live inside a `.diff.gz`, which is a
  different shape than a `debian.tar.*`; skipped with an honest error. Handling it means
  reconstructing files from a unified diff — roadmap material.
- **Fedora's zlib is retired** (`dead.package`, obsoleted by zlib-ng): reported as
  "retired", which is a data fact. Fedora simply contributes no zlib patches.
- **Needs-review is the largest bucket** (182 of 405): expected, since most distro patches
  are written against older releases. Per-hunk verification would resolve many of these;
  roadmap material.
- **Not deployed**: the site is generated into `site/` but no repository is published yet;
  the weekly workflow (`.github/workflows/update.yml`) has not run. Both need the public
  repository, plus `HOMECOMING_CONTACT_URL` set in the workflow environment (already wired
  to `github.repository`).
- The User-Agent currently identifies as "prototype, not yet published" until
  `HOMECOMING_CONTACT_URL` is set at runtime.

## Reproduction

```sh
uv sync
uv run homecoming run        # ~20 min cold; minutes warm
uv run homecoming top --min-families 2   # the 11 cross-distro candidates
uv run homecoming publish    # ./site
```

The database (`data/homecoming.sqlite`), the caches (`.cache/`), the drafts (`drafts/`)
and the site (`site/`) are all rebuildable and git-ignored.
