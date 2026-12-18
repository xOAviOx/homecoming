# Roadmap

## Done (December 2026)

- Pipeline: resolve → collect → normalize → group → verify → rank → publish, each stage a
  rerunnable CLI command over one SQLite database.
- Collectors for Debian (index + checksum-verified tarballs), Fedora (repo per package,
  spec parsing with macro expansion), Alpine and Gentoo (sparse monorepo checkouts).
- Fingerprint-based cross-distro grouping, git-based upstream verification, explainable
  ranking, static site, draft generator (writes files, sends nothing).
- Test suite (unit + a full local pipeline over fixture repos), docs, weekly CI workflow.
- Full 40-project run on real data (December 2026): 161 packages, 419 patches, 382 groups;
  159 candidate fixes missing or possibly missing upstream, 11 of them carried by 2+
  unrelated distributions, 67 already upstream. Site generated and browser-tested.

## Now (the next two days)

1. Review `homecoming stats` after each run. The two standing errors are documented
   limitations (pcre2's old Debian source format, Fedora's retired zlib); a *new* error is
   usually a Repology mapping gap — fix it per project with `packages`/`exclude`.
2. Publish the site (GitHub Pages) and turn on the weekly workflow
   (`.github/workflows/update.yml`). Set `HOMECOMING_CONTACT_URL` in the workflow to the
   repository URL.
3. Read the top of `homecoming top` like a maintainer would: are the top candidates real
   bugs? Tune thresholds (`grouping.py`) or ranking points (`rank.py`) only with evidence.

## Next (January 2027)

- Send the first 3–5 real fixes upstream, using `homecoming draft`, crediting the original
  authors. This is the project's proof of life; one landed fix is worth more than any
  feature.
- More projects on the list (review each: Repology page, upstream repo, sanity of the
  first collect). Target ~100 before proposing.
- openSUSE and Arch collectors (both are repo-per-package like Fedora; cheap to add, and
  both are new families).
- Publish the SQLite snapshot as a release asset next to `data.json`.

## GSoC 2027 timeline (dates verified December 2026)

| When | What |
| --- | --- |
| Jan 18 – Feb 2 | Mentoring organizations apply. Talk to prospective mentors now, with the running site as evidence. |
| Feb 18 | Accepted organizations announced. |
| Mar 15 – 30 (18:00 UTC) | Proposal window. Candidates: Debian and openSUSE (both mentoring in 2026), Fedora (last seen 2025). |
| Apr 29 | Accepted projects announced. |
| May – Aug | 12 weeks standard (up to 22). |

What a proposal would promise: more distros and projects, per-hunk verification for
needs-review patches, the drop-your-patch checker for packagers, and published history so
"already upstream" results can retire distro patches automatically (with human review).

## Standing questions

- GitHub disables scheduled workflows after 60 days without repository activity. Once the
  weekly run is live, either land commits regularly (the honest fix) or accept manual
  `workflow_dispatch` runs.
- Where to host: any public git host with free Actions-style CI works; the workflow uses
  only `uv`, git and Pages-equivalent static hosting.
