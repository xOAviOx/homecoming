import pytest

from homecoming.patchparse import parse_patch


def lines(*parts: str) -> bytes:
    return ("\n".join(parts) + "\n").encode()


DEP3 = lines(
    "Description: Check the stream state before use",
    " Without this, inflate() crashes on a half-initialised stream.",
    "Author: Jane Doe <jane@example.org>",
    "Bug: https://example.org/zlib/issues/1",
    "Forwarded: https://example.org/zlib/pull/2",
    "Last-Update: 2024-01-02",
    "---",
    "--- a/inflate.c",
    "+++ b/inflate.c",
    "@@ -10,7 +10,7 @@ int inflate(z_streamp strm)",
    "     int ret;",
    "     unsigned in, out;",
    " ",
    "-    if (strm == Z_NULL)",
    "+    if (strm == Z_NULL || strm->state == Z_NULL)",
    "         return Z_STREAM_ERROR;",
    "     state = strm->state;",
    "     in = strm->avail_in;",
)

# The same change as DEP3: other line numbers, less context, tabs and extra spaces.
GIT_MBOX = lines(
    "From 0123456789abcdef0123456789abcdef01234567 Mon Sep 17 00:00:00 2001",
    "From: John Roe <john@example.org>",
    "Date: Tue, 2 Jan 2024 10:00:00 +0000",
    "Subject: [PATCH 2/3] inflate: reject streams without",
    " state",
    "",
    "Fixes a crash.",
    "---",
    " inflate.c | 2 +-",
    " 1 file changed, 1 insertion(+), 1 deletion(-)",
    "",
    "diff --git a/inflate.c b/inflate.c",
    "index 1111111..2222222 100644",
    "--- a/inflate.c",
    "+++ b/inflate.c",
    "@@ -42,5 +42,5 @@",
    "     unsigned in, out;",
    " ",
    "-    if (strm == Z_NULL)",
    "+\tif (strm == Z_NULL   ||   strm->state == Z_NULL)",
    "         return Z_STREAM_ERROR;",
    "     state = strm->state;",
    "-- ",
    "2.43.0",
)

# The same change again, as a quilt-style diff against versioned directories.
QUILT = lines(
    "--- zlib-1.3.orig/inflate.c\t2024-01-01 00:00:00.000000000 +0000",
    "+++ zlib-1.3/inflate.c\t2024-01-02 00:00:00.000000000 +0000",
    "@@ -12,3 +12,3 @@",
    " ",
    "-    if (strm == Z_NULL)",
    "+    if (strm == Z_NULL || strm->state == Z_NULL)",
    "         return Z_STREAM_ERROR;",
)


def simple_diff(path: str = "inflate.c", new_line: str = "+    return Z_OK;") -> list[str]:
    return [
        f"--- a/{path}",
        f"+++ b/{path}",
        "@@ -1,3 +1,3 @@",
        " int f(void) {",
        "-    return 0;",
        new_line,
        " }",
    ]


def test_dep3_header_fields():
    parsed = parse_patch(DEP3, "fix-state.patch")
    assert parsed.subject == "Check the stream state before use"
    assert parsed.author == "Jane Doe <jane@example.org>"
    assert parsed.forwarded == "yes"
    assert parsed.meta["bug"] == "https://example.org/zlib/issues/1"
    assert parsed.files == ["inflate.c"]
    assert (parsed.n_blocks, parsed.lines_added, parsed.lines_removed) == (1, 1, 1)


def test_git_format_patch_header():
    parsed = parse_patch(GIT_MBOX, "0002-inflate.patch")
    assert parsed.subject == "inflate: reject streams without state"
    assert parsed.author == "John Roe <john@example.org>"
    assert parsed.meta["git-sha"] == "0123456789abcdef0123456789abcdef01234567"
    assert parsed.files == ["inflate.c"]


def test_same_change_has_same_fingerprints_across_formats():
    dep3, mbox, quilt = (parse_patch(raw) for raw in (DEP3, GIT_MBOX, QUILT))
    assert dep3.fingerprints
    assert dep3.fingerprints == mbox.fingerprints == quilt.fingerprints
    assert quilt.files == ["inflate.c"]


def test_different_change_has_different_fingerprints():
    first = parse_patch(lines(*simple_diff()))
    second = parse_patch(lines(*simple_diff(new_line="+    return Z_ERRNO;")))
    other_file = parse_patch(lines(*simple_diff(path="deflate.c")))
    assert first.fingerprints.keys().isdisjoint(second.fingerprints)
    assert first.fingerprints.keys().isdisjoint(other_file.fingerprints)


def test_hunk_boundaries_do_not_change_fingerprints():
    one_hunk = lines(
        "--- a/f.c", "+++ b/f.c", "@@ -1,5 +1,5 @@", " a", "-b", "+B", " c", "-d", "+D", " e"
    )
    two_hunks = lines(
        "--- a/f.c", "+++ b/f.c", "@@ -2 +2 @@", "-b", "+B", "@@ -4 +4 @@", "-d", "+D"
    )
    first, second = parse_patch(one_hunk), parse_patch(two_hunks)
    assert first.n_blocks == second.n_blocks == 2
    assert first.fingerprints == second.fingerprints


def test_removed_line_that_looks_like_a_file_header_stays_in_its_hunk():
    raw = lines(
        "--- a/schema.sql",
        "+++ b/schema.sql",
        "@@ -1,3 +1,3 @@",
        " CREATE TABLE t (id INTEGER);",
        "--- old comment",
        "+++ new comment",
        " SELECT 1;",
    )
    parsed = parse_patch(raw)
    assert parsed.files == ["schema.sql"]
    assert (parsed.n_blocks, parsed.lines_added, parsed.lines_removed) == (1, 1, 1)


def test_no_newline_marker_is_ignored():
    raw = lines(
        "--- a/f.txt",
        "+++ b/f.txt",
        "@@ -1 +1 @@",
        "-old",
        "\\ No newline at end of file",
        "+new",
        "\\ No newline at end of file",
    )
    parsed = parse_patch(raw)
    assert (parsed.n_blocks, parsed.lines_added, parsed.lines_removed) == (1, 1, 1)


def test_crlf_patch_matches_lf_patch():
    lf = lines(*simple_diff())
    crlf = lf.replace(b"\n", b"\r\n")
    assert parse_patch(crlf).fingerprints == parse_patch(lf).fingerprints
    assert parse_patch(crlf).files == ["inflate.c"]


def test_multiple_files_and_new_file():
    raw = lines(
        "diff --git a/src/a.c b/src/a.c",
        *simple_diff("src/a.c"),
        "diff --git a/src/new.c b/src/new.c",
        "new file mode 100644",
        "--- /dev/null",
        "+++ b/src/new.c",
        "@@ -0,0 +1,2 @@",
        "+int g(void);",
        "+int h(void);",
    )
    parsed = parse_patch(raw)
    assert parsed.files == ["src/a.c", "src/new.c"]
    assert parsed.n_blocks == 2
    assert parsed.lines_added == 3


def test_text_without_a_diff_has_no_blocks():
    parsed = parse_patch(b"this is not a patch\n", "notes.patch")
    assert parsed.files == []
    assert parsed.fingerprints == {}
    assert parsed.subject == "notes"


def test_punctuation_only_block_is_not_fingerprinted():
    raw = lines("--- a/f.c", "+++ b/f.c", "@@ -1,2 +1,3 @@", " int x;", "+}", " int y;")
    parsed = parse_patch(raw)
    assert parsed.fingerprints == {}
    assert parsed.lines_added == 1


@pytest.mark.parametrize(
    ("header", "forwarded", "intent"),
    [
        ([], "unknown", "unknown"),
        (["Forwarded: no"], "no", "unknown"),
        (["Forwarded: not-needed"], "not-needed", "distro-specific"),
        (["Forwarded: https://example.org/pr/1"], "yes", "unknown"),
        (["Bug: https://example.org/1"], "yes", "unknown"),
        (["Origin: upstream, https://example.org/commit/abc"], "unknown", "backport"),
        (["Applied-Upstream: 1.2.3"], "unknown", "backport"),
        (["Upstream-Status: Inappropriate [distro specific]"], "not-needed", "distro-specific"),
        (["Upstream-Status: Backport"], "yes", "backport"),
        (["Fix it.", "", "(cherry picked from commit 0123abc)"], "unknown", "backport"),
    ],
)
def test_forwarded_and_intent(header, forwarded, intent):
    parsed = parse_patch(lines(*header, *simple_diff()), "fix.patch")
    assert (parsed.forwarded, parsed.intent) == (forwarded, intent)


def test_distro_name_in_filename_marks_distro_specific():
    raw = lines(*simple_diff())
    assert parse_patch(raw, "zlib-1.2-gentoo-paths.patch").intent == "distro-specific"
    assert parse_patch(raw, "files/zlib-1.2-fix-overflow.patch").intent == "unknown"


def test_build_only_flag():
    assert parse_patch(lines(*simple_diff("configure.ac"))).build_only is True
    assert parse_patch(lines(*simple_diff("cmake/FindZ.cmake"))).build_only is True
    assert parse_patch(lines(*simple_diff("inflate.c"))).build_only is False
    assert parse_patch(b"no diff here\n").build_only is False


def test_subject_falls_back_to_filename():
    parsed = parse_patch(lines(*simple_diff()), "0003-fix-null_deref.patch")
    assert parsed.subject == "fix null deref"


def test_encoded_subject_is_decoded():
    raw = lines("Subject: =?UTF-8?q?Fix_caf=C3=A9_parsing?=", "", *simple_diff())
    assert parse_patch(raw).subject == "Fix café parsing"
