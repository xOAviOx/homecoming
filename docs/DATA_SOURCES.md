# Data sources

Where every byte comes from, the politeness rules we follow, and the quirks verified while
building the collectors. All endpoints checked December 2026. Anonymous read access everywhere;
no accounts, no tokens.

Before bulk requests, set `HOMECOMING_CONTACT_URL` to this project's published repository
URL. It lands in the User-Agent (`homecoming/<version> (+<url>)`); Repology asks for an agent
naming a source repository with an issue tracker. Until the repository is public the agent
reads "prototype, not yet published" — keep the request volume tiny (the seed list is 40
requests per week, comfortably within Repology's guidance of ≤1 request/second and modest
daily totals).

## Repology — who packages what (stage 1)

- Endpoint: `https://repology.org/api/v1/project/<name>` — the `name` in `projects.toml` is
  the Repology project name.
- Rate: at most 1 request/second; the code sleeps 1.2 s between requests. Responses are
  cached for 7 days in `.cache/repology/<name>.json`; `homecoming resolve --refresh` ignores
  the cache.
- Fields used: `repo`, `srcname`, `status`. Repo keys of interest: `debian_unstable`,
  `fedora_rawhide`, `alpine_edge`, `gentoo`.
- Selection: keep `srcname`s with `status != "legacy"` per distro, falling back to legacy
  ones when a distro has nothing newer; dedupe by `srcname` (per-binary rows collapse;
  several versions of one source package collapse). `projects.toml` can override per project
  and distro with `packages` (replace) or `exclude` (drop).
- `mingw-*` packages (Fedora's Windows cross-builds) are skipped by default: their patches
  serve a platform upstream does not ship. Name one under `packages` only if its patches
  really belong to the project.
- Verified quirks:
  - Project `zlib` on `fedora_rawhide` returns only `mingw-zlib` — the native `zlib` package
    is simply absent from that project's entries. The seed list therefore names
    `packages = { fedora = ["zlib"] }` for zlib. Expect similar holes elsewhere; fix them the
    same way, and only after checking Repology's page for the project.
  - Project names are not always the package name you would guess: Little CMS is project
    `lcms` (Debian's source package is `lcms2`), Google's snappy is `snappy-compression`
    (plain `snappy` belongs to a cluster of unrelated projects). An all-dashes resolve line
    means the name is wrong — the API answers an empty list, not an error.
  - Fedora retires packages by leaving a repository with only a `dead.package` marker
    (`zlib` was obsoleted by zlib-ng). The collector reports it as "retired"; that is a
    data fact, not a bug.
  - `libpng` maps to `libpng1.6` (Debian), `mingw-libpng`, `libpng12`, `libpng15` (Fedora),
    `media-libs/libpng` + `media-libs/libpng-compat` (Gentoo). The legacy ones are dropped
    automatically; `exclude` exists for the rest (and `openssl` excludes Gentoo's
    `dev-libs/openssl-compat`, whose 1.1-era patches are noise against the 3.x tree).
  - Alpine entries repeat per binary sub-package; Gentoo `srcname` carries a category prefix.

## Debian (stage 2)

- Index: `https://deb.debian.org/debian/dists/sid/main/source/Sources.xz` (~12 MB, serves
  ETag/Last-Modified). The collector sends `If-None-Match` and honors 304; the index and its
  ETag are cached under `.cache/debian/`. Parsing keeps the newest version per package
  (proper Debian version comparison, epochs and `~` included).
- Patches: the entry's `*.debian.tar.*` from the pool, checksum-verified against the index,
  read **in memory** (never extracted to disk — a hostile archive cannot write anywhere), and
  the patches taken in `debian/patches/series` order (comments, missing entries and options
  like `-p1` handled). Native packages have no `debian` tarball and by definition carry no
  patch set. Caps: 50 MB per tarball, 2 MB per patch.
- Web links: `https://sources.debian.org/src/<pkg>/<version>/debian/patches/<file>/` and
  `https://tracker.debian.org/pkg/<pkg>`.
- Politeness: one index fetch (usually a 304) and one tarball per changed package per run.

## Fedora (stage 2)

- One git repository per package: `https://src.fedoraproject.org/rpms/<pkg>.git`, branch
  `rawhide`. A Pagure→Forgejo migration is planned upstream; only the base URL in
  `FedoraCollector` would change.
- Revision token: `git ls-remote` of the branch (cheap; no clone when nothing changed).
  Collect does a depth-1 clone into `.cache/fedora/<pkg>`, reads `<pkg>.spec`, and takes
  patch files named by `Patch<N>:` lines, expanding `%global`/`%define` macros and
  `Name`/`Version` tags. Only files present in the repo are collected — a `Patch:` that
  refers to a lookaside-downloaded file is skipped, and so are symlinks and >2 MB files.
- Web links: `https://src.fedoraproject.org/rpms/<pkg>/blob/<head>/f/<file>`.

## Alpine (stage 2)

- One monorepo: `https://gitlab.alpinelinux.org/alpine/aports.git`. The checkout is fetched
  from Alpine's own GitHub mirror, `https://github.com/alpinelinux/aports`, because
  gitlab.alpinelinux.org answers HTTP 418 (its anti-bot response) to some cloud IPs — seen
  from GitHub runners, where it wiped out every Alpine package; the mirror serves identical
  commits and web links stay on gitlab. One fetch per run with a sparse cone over the
  candidate directories `main/<pkg>`, `community/<pkg>`, `testing/<pkg>` and
  `--filter=blob:none` — only wanted package directories are downloaded.
- Revision token: `git rev-parse HEAD:<dir>` (the tree id; changes exactly when the package
  does). Patches: `*.patch`/`*.diff` in the package directory, applied in the order the
  filenames appear in `APKBUILD`'s `source=`. Version from `pkgver=`.
- Web links: `https://gitlab.alpinelinux.org/alpine/aports/-/blob/<head>/<dir>/<file>`.

## Gentoo (stage 2)

- One monorepo: `https://github.com/gentoo/gentoo.git`, sparse cone over the mapped
  `<category>/<pkg>` directories. Revision token: tree id of the package directory.
- Patches: `<category>/<pkg>/files/**/*.patch` recursively (Gentoo nests versioned patch
  sets in subdirectories). Version: newest non-`9999` ebuild (live ebuilds build from git
  and describe no release).
- Web links: `https://github.com/gentoo/gentoo/blob/<head>/<dir>/files/<file>`.

## Upstream projects (stage 5)

- Shallow clone of the default branch into `.cache/upstream/<project>`, refreshed each
  verify run; patches are tested with `git apply --check` (see `docs/ARCHITECTURE.md`,
  "Verification"). `subdir` in `projects.toml` selects the source root for repositories that
  nest it (libexpat builds from `expat/`).
- All seed-list upstream URLs were verified reachable by `git ls-remote` in December 2026.

## General safety rules in the collectors

- Package names from Repology are outside data: they are validated against a strict pattern
  (`collectors/base.py:check_name`) before they ever become a path or URL component.
- Symlinks are never followed. Sizes are capped. Debian tarballs are checksum-verified and
  read in memory only.
