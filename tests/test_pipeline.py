"""The whole pipeline after resolve, on a local upstream repository and fake distros."""

import json

import pytest

from homecoming import collect, draft, grouping, normalize, rank, report, site, verify
from homecoming.collectors.base import Collected, CollectedPatch, CollectError
from homecoming.config import ConfigError, Settings
from homecoming.context import Context

FIX_DEBIAN = b"""\
Description: Accept zero in f()
 f(0) returned 0 by accident, not on purpose.
Author: Jane Doe <jane@example.org>
Forwarded: no
Last-Update: 2020-01-02
--- a/src/a.c
+++ b/src/a.c
@@ -1,5 +1,5 @@
 int f(int x) {
-    if (x > 0)
+    if (x >= 0)
         return x;
     return 0;
 }
"""
FIX_FEDORA = b"""\
--- demo-1.0.orig/src/a.c\t2024-01-01 00:00:00.000000000 +0000
+++ demo-1.0/src/a.c\t2024-01-02 00:00:00.000000000 +0000
@@ -1,3 +1,3 @@
 int f(int x) {
-    if (x > 0)
+\tif (x >=  0)
         return x;
"""
ALREADY = b"""\
--- a/src/a.c
+++ b/src/a.c
@@ -7,3 +7,3 @@
 int g(void) {
-    return 1;
+    return 2;
 }
"""
CONFLICT = b"""\
--- a/src/a.c
+++ b/src/a.c
@@ -11,3 +11,3 @@
 int h(void) {
-    return 7;
+    return 8;
 }
"""
DISTRO_ONLY = b"""\
Description: Install into /usr
Forwarded: not-needed
--- a/Makefile
+++ b/Makefile
@@ -1 +1 @@
-PREFIX = /usr/local
+PREFIX = /usr
"""


class FakeCollector:
    def __init__(self, distro: str, packages: dict[str, dict[str, bytes]]) -> None:
        self.distro = distro
        self.packages = packages
        self.collected: list[str] = []

    def prepare(self, ctx, names) -> None:
        pass

    def revision(self, ctx, name: str) -> str:
        if name not in self.packages:
            raise CollectError("no such package")
        return str(sorted(self.packages[name].items()))

    def collect(self, ctx, name: str) -> Collected:
        self.collected.append(name)
        patches = [
            CollectedPatch(filename, raw, f"https://{self.distro}.test/{name}/{filename}")
            for filename, raw in self.packages[name].items()
        ]
        return Collected("1.0", f"https://{self.distro}.test/{name}", patches)


@pytest.fixture
def distros(ctx):
    project_id = ctx.projects()[0]["id"]
    ctx.conn.executemany(
        "INSERT INTO package (project_id, distro, name) VALUES (?, ?, ?)",
        [
            (project_id, "debian", "demo"),
            (project_id, "fedora", "demo"),
            (project_id, "alpine", "x"),
        ],
    )
    ctx.conn.commit()
    return [
        FakeCollector(
            "debian",
            {"demo": {"fix.patch": FIX_DEBIAN, "paths.patch": DISTRO_ONLY, "g.patch": ALREADY}},
        ),
        FakeCollector("fedora", {"demo": {"demo-zero.patch": FIX_FEDORA, "h.patch": CONFLICT}}),
        FakeCollector("alpine", {}),
    ]


def run_all(ctx, collectors) -> dict[str, dict[str, int]]:
    return {
        "collect": collect.run(ctx, collectors),
        "normalize": normalize.run(ctx),
        "group": grouping.run(ctx),
        "verify": verify.run(ctx),
        "rank": rank.run(ctx),
    }


def by_title(ctx) -> dict[str, dict]:
    return {group["title"]: group for group in report.load_groups(ctx.conn)}


def test_pipeline_finds_the_shared_fix(ctx, distros):
    stats = run_all(ctx, distros)
    assert stats["collect"] == {
        "packages_collected": 2,
        "patches_added": 5,
        "errors": 1,
        "patches_removed": 0,
    }
    assert stats["group"]["groups"] == 4
    assert stats["group"]["groups_with_2plus_patches"] == 1
    assert stats["rank"] == {"groups_ranked": 4, "candidates_in_2plus_families": 1}

    groups = report.load_groups(ctx.conn)
    best = groups[0]
    assert best["title"] == "Accept zero in f()"
    assert (best["status"], best["intent"], best["view"]) == (
        "not-in-upstream",
        "candidate",
        "candidate",
    )
    assert (best["n_patches"], best["n_families"], best["distros"]) == (2, 2, ["Debian", "Fedora"])
    # 30 two families, 25 applies, 5 never forwarded, 10 carried since 2020.
    assert best["score"] == 70
    assert [m["filename"] for m in best["members"]] == ["fix.patch", "demo-zero.patch"]

    titles = by_title(ctx)
    assert titles["g"]["view"] == "upstream"
    assert (titles["h"]["status"], titles["h"]["view"]) == ("needs-review", "candidate")
    assert (titles["Install into /usr"]["intent"], titles["Install into /usr"]["view"]) == (
        "distro-specific",
        "other",
    )
    error = ctx.conn.execute("SELECT error FROM package WHERE distro = 'alpine'").fetchone()
    assert error["error"] == "no such package"


def test_second_run_skips_unchanged_packages_and_keeps_results(ctx, distros):
    run_all(ctx, distros)
    before = by_title(ctx)
    for collector in distros:
        collector.collected.clear()

    stats = run_all(ctx, distros)
    assert stats["collect"] == {"packages_unchanged": 2, "errors": 1}
    assert stats["normalize"]["patches_parsed"] == 0
    assert stats["verify"]["patches_checked"] == 0
    assert [collector.collected for collector in distros] == [[], [], []]
    assert by_title(ctx) == before


def test_changed_and_dropped_patches_are_picked_up(ctx, distros):
    run_all(ctx, distros)
    debian, fedora = distros[0].packages["demo"], distros[1].packages["demo"]
    del debian["g.patch"]
    fedora["h.patch"] = ALREADY

    stats = run_all(ctx, distros)
    assert stats["collect"]["patches_removed"] == 1
    assert stats["collect"]["patches_changed"] == 1
    titles = by_title(ctx)
    assert "g" not in titles
    assert titles["h"]["status"] == "in-upstream"


def test_new_upstream_commit_triggers_a_recheck(ctx, distros, upstream, make_repo):
    run_all(ctx, distros)
    fixed = (upstream / "src/a.c").read_text().replace("x > 0", "x >= 0")
    make_repo(upstream, {"src/a.c": fixed})

    stats = run_all(ctx, distros)
    assert stats["verify"]["patches_checked"] == 5
    best = by_title(ctx)["Accept zero in f()"]
    assert (best["status"], best["view"], best["score"]) == ("in-upstream", "upstream", 0)


def test_project_filter_limits_every_stage(ctx, distros, tmp_path):
    with pytest.raises(ConfigError, match="nope"):
        Context.open(ctx.settings, only=["nope"])
    only_demo = Context.open(ctx.settings, only=["demo"], log=lambda message: None)
    try:
        assert [project["name"] for project in only_demo.projects()] == ["demo"]
    finally:
        only_demo.close()


def test_publish_writes_the_site(ctx, distros, tmp_path):
    run_all(ctx, distros)
    out = tmp_path / "site"
    assert site.run(ctx, out) == {"groups_published": 4}

    index = (out / "index.html").read_text()
    assert "Accept zero in f()" in index
    assert (out / "style.css").is_file() and (out / "app.js").is_file()

    data = json.loads((out / "data.json").read_text())
    assert data["summary"]["shared_candidates"] == 1
    best = data["groups"][0]
    page = (out / best["url"]).read_text()
    assert "https://debian.test/demo/fix.patch" in page
    assert "https://fedora.test/demo/demo-zero.patch" in page
    assert "Jane Doe &lt;jane@example.org&gt;" in page
    assert "if (x &gt;= 0)" in page

    # A group that disappears must not leave its page behind.
    stale = out / "g" / "demo" / "000000000000.html"
    stale.write_text("old")
    site.run(ctx, out)
    assert not stale.exists()


def test_patch_text_cannot_inject_markup(ctx, distros, tmp_path):
    distros[1].packages["demo"]["x.patch"] = (
        b"Subject: <script>alert(1)</script>\n"
        b"--- a/src/a.c\n+++ b/src/a.c\n@@ -11,3 +11,3 @@\n int h(void) {\n"
        b"-    return 3;\n+    return 4; /* </pre><script>alert(2)</script> */\n }\n"
    )
    run_all(ctx, distros)
    out = tmp_path / "site"
    site.run(ctx, out)
    group = by_title(ctx)["<script>alert(1)</script>"]
    for page in (out / "index.html", out / group["url"]):
        assert "<script>alert" not in page.read_text()


def test_draft_writes_files_and_credits_the_author(ctx, distros, tmp_path):
    run_all(ctx, distros)
    best = report.load_groups(ctx.conn)[0]
    target = draft.write_draft(ctx.conn, "demo", best["key"][:6], tmp_path / "drafts")

    assert (target / "change.patch").read_bytes() == FIX_DEBIAN
    text = (target / "PR.md").read_text()
    assert text.startswith("# Accept zero in f()\n")
    assert "Co-authored-by: Jane Doe <jane@example.org>" in text
    assert "- Debian `demo` 1.0: [fix.patch](https://debian.test/demo/fix.patch)" in text
    assert (
        "- Fedora `demo` 1.0: [demo-zero.patch](https://fedora.test/demo/demo-zero.patch)" in text
    )
    assert "> Description: Accept zero in f()" in text
    assert "missing upstream" in text

    with pytest.raises(draft.DraftError):
        draft.write_draft(ctx.conn, "demo", "zzzz", tmp_path / "drafts")


def test_projects_file_is_the_source_of_truth(ctx, distros):
    run_all(ctx, distros)
    ctx.settings.projects_file.write_text(
        '[[project]]\nname = "other"\nupstream = "https://example.org/other.git"\n'
    )
    ctx.sync_projects()
    assert [project["name"] for project in ctx.projects()] == ["other"]
    assert ctx.conn.execute("SELECT COUNT(*) FROM patch").fetchone()[0] == 0


def test_settings_user_agent_names_the_contact_url(tmp_path):
    settings = Settings(
        tmp_path / "db", tmp_path / "cache", tmp_path / "p.toml", "https://x.test/repo"
    )
    assert settings.user_agent.endswith("(+https://x.test/repo)")
