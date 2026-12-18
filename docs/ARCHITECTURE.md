# Architecture

One pipeline, seven stages, one SQLite file. Each stage is a CLI command (`homecoming <stage>`)
over that file, and `homecoming run` chains stages 1–6. Every stage is safe to rerun; each
recomputes exactly what its inputs changed (see "Incrementality").

```
projects.toml
      │
      ▼
1 resolve     Repology API            → package      (name per distro)
      ▼
2 collect     distro adapters         → patch         (raw bytes, unchanged)
      ▼
3 normalize   parse_patch             → patch meta + fingerprint
      ▼
4 group       fingerprint similarity  → patch_group, group_member, patch_link
      ▼
5 verify      git apply --check       → patch.upstream_status
      ▼
6 rank        families, score, reasons → patch_group
      ▼
7 publish     jinja2                  → site/ (static HTML + data.json)
```

| Stage | Module | Reads | Writes |
| --- | --- | --- | --- |
| 1 resolve | `resolve.py` | `projects.toml`, Repology (cached 7 days) | `package` |
| 2 collect | `collect.py` + `collectors/` | `package` | `patch` (raw), `package.version/revision` |
| 3 normalize | `normalize.py`, `patchparse.py` | `patch.raw` | `patch` metadata, `fingerprint` |
| 4 group | `grouping.py` | `fingerprint` | `patch_group`, `group_member`, `patch_link` |
| 5 verify | `verify.py` | `patch.raw`, upstream git | `patch.upstream_status`, `project.upstream_head` |
| 6 rank | `rank.py` | groups + members | `patch_group` score/title/reasons |
| 7 publish | `site.py` | everything | `site/` (regenerated from scratch) |

## Data model

One file, `data/homecoming.sqlite` (override with `HOMECOMING_DB`). Schema version lives in
`PRAGMA user_version`; a mismatch is a hard error, and the fix is to delete the file and
rerun — the database is a cache, not a record. All foreign keys cascade, so removing a
project from `projects.toml` and rerunning leaves nothing behind.

| Table | Holds | Written by |
| --- | --- | --- |
| `project` | one row per `projects.toml` entry, plus upstream HEAD last verified | `context.sync_projects`, verify |
| `package` | a distro's package for a project: version, revision token, source URL, last-collect error | resolve, collect |
| `patch` | one patch file: raw bytes, sha256, position in the apply order, source URL, then parsed metadata and verification status | collect, normalize, verify |
| `fingerprint` | (patch, fingerprint) → weight | normalize |
| `patch_group` | one equivalence class: key, title, counts, status, intent, score, reasons | group, rank |
| `group_member` | group ↔ patch | group |
| `patch_link` | "contains" relations between patches in *different* groups | group |
| `run` | one journal row per stage invocation with its stats | every stage |

## Fingerprints

(reference: `patchparse.py`, `PARSER_VERSION = 1`)

A fingerprint identifies *one change block*: a maximal run of removed/added lines between
context lines, within one hunk, in one file. Construction:

1. Normalize every removed/added line: collapse whitespace runs to one space, trim. Drop
   lines that become empty.
2. Skip the block if no line contains an alphanumeric character (a brace-shuffle or blank
   block says nothing about which change this is).
3. Digest SHA-1 over: the file's **basename**, then `\n-<line>` for each normalized removed
   line, then `\n+<line>` for each added line. The fingerprint is the first 16 hex characters.
4. Weight = number of normalized lines in the block. Identical blocks within one patch
   accumulate weight.

What this buys: two patches for the same change written by different distros usually have the
same basename and the same normalized removed/added lines even when line numbers, context,
surrounding hunks and file paths differ. Whitespace normalization absorbs reindentation (a
one-tab Fedora patch still matches Debian's four-space one). Basename-only matching absorbs
`a/src/x.c` vs `demo-1.0.orig/src/x.c` path differences — which `verify` handles separately
by trying strip levels.

## Grouping

(reference: `grouping.py`; runs within a single project, never across projects)

For two patches, with signatures as fingerprint→weight maps:

- **Jaccard** = shared / union, where shared = Σ min(weight_a, weight_b) over shared
  fingerprints and union = total_a + total_b − shared.
- **Containment** = shared / min(total_a, total_b): how much of the smaller patch the larger
  one covers.

Candidate pairs are those sharing at least one fingerprint (cheap: bucket by fingerprint).
Union-find merges pairs with **Jaccard ≥ 0.8** (`GROUP_THRESHOLD`). Pairs that fail that but
reach **containment ≥ 0.9** (`CONTAIN_THRESHOLD`) become `patch_link` rows instead: one change
that is a superset of another (a bug fix folded into a bigger backport) should not be called
the same change, but the relation is worth showing. Links are dropped when both ends land in
the same group anyway.

Patches with no readable diff still group when byte-identical: their signature is the literal
`sha256:<hex>` with weight 1. The group **key** is the first 12 characters of the smallest
member's sha256 — stable across reruns, unique per project, and safe in a URL.

## Verification

(reference: `verify.py`)

For each patch, against a depth-1 checkout of the upstream's default branch (refreshed each
run; `subdir` from `projects.toml` becomes `git apply --directory=`):

- try `git apply --check` **forward** and **reverse**, at strip levels **-p1, -p0, -p2**
  (distros disagree on how many leading path components a patch carries);
- reverse-only ⇒ **in-upstream**: the tree already contains the change, so removing it
  requires exactly the patch;
- forward-only ⇒ **not-in-upstream**: the change is missing and applies cleanly;
- both or neither ⇒ **needs-review**: both usually means the patch conflicts with itself
  (upstream has part of it); neither means it was written against an older release. A person
  decides.
- patches with no readable diff ⇒ **no-diff**.

A patch is rechecked only when `checked_head` differs from the upstream's current HEAD, so a
week with no upstream activity costs nothing. Git is the diff engine on purpose: it applies
context and fuzz the same way a maintainer's tree does.

## Ranking

(reference: `rank.py`)

Per group, over its member patches:

- **Status rollup**: if *any* member is in-upstream, the group is in-upstream (the others
  only fail to apply because they were written against older releases). Order of preference:
  in-upstream, not-in-upstream, needs-review, unchecked, no-diff.
- **Intent rollup**: any backport member makes the group a backport (not a candidate); all
  distro-specific or all build-only groups sink; otherwise **candidate**.

Score, with every point logged as a reason string (shown on the site and in `top`):

| Signal | Points |
| --- | --- |
| each extra unrelated *family* carrying the change | +30 |
| applies cleanly to upstream HEAD | +25 |
| links a bug report or CVE (DEP-3 `Bug*`, or CVE id in subject/filename) | +10 |
| `Forwarded: no` on any member | +5 |
| age, +2 per year carried, capped at +10 (from `Last-Update`/`Date`) | 0..+10 |
| intent is backport, distro-specific or build-only | −40 |

Families, not distros: Debian/Fedora/Alpine/Gentoo each count once, no matter how many of
their packages carry the patch, and derivatives would inherit a family rather than add one.
The floor is 0. The **representative** patch (the one shown in full) is a member that has the
group's status, names an author, and has the lowest id — in that order of preference.

`is_open_candidate` (intent = candidate, status = not-in-upstream/needs-review/unchecked) is
what the site's default view and `homecoming top` show; "already upstream" groups are kept
too, because "you can drop this patch" is also actionable for packagers.

## Publishing

`site.py` regenerates `site/` from scratch each run (stale group pages must not linger): one
`index.html` with counts and a filterable table, one page per group under `g/<project>/<key>.html`
with members, reasons, related (contains) groups and the representative patch (capped at
150,000 characters), plus `data.json` for programmatic use. Static files only: GitHub Pages,
zero cost. Patch text is rendered escaped; collectors build only `https` URLs; no inline
scripts.

## Incrementality and failure handling

- Each collector exposes a **revision token**: Debian's source version, Fedora's branch HEAD
  commit, Alpine's/Gentoo's tree id of the package directory (changes exactly when the
  package does). Collect skips packages whose token is unchanged and error-free. The
  monorepos are fetched once per run with a sparse cone (`--filter=blob:none`) covering only
  the wanted package directories.
- A patch whose bytes changed under the same filename has its derived columns reset
  (`parser_version = 0`, `upstream_status = NULL`), so normalize and verify redo just it.
- A package that fails is recorded in `package.error` (max 500 chars) and skipped; the run
  continues. `homecoming stats` lists every error. A whole-distro failure (mirror down) marks
  its packages, never the run.
- `run` journals stats per stage, so any oddity is visible as numbers, e.g.
  `projects_missing_a_distro` after resolve.
