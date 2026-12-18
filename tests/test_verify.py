from homecoming.verify import IN_UPSTREAM, NEEDS_REVIEW, NOT_IN_UPSTREAM, check_patch


def diff(old: str, new: str, start: int, old_path: str = "a/src/a.c", new_path: str = "b/src/a.c"):
    return (
        f"--- {old_path}\n+++ {new_path}\n@@ -{start},3 +{start},3 @@\n"
        f" int {'fgh'[(start - 1) // 4 % 3]}({'int x' if start == 1 else 'void'}) {{\n"
        f"-{old}\n+{new}\n"
        f" {'        return x;' if start == 1 else '}'}\n"
    ).encode()


MISSING = diff("    if (x > 0)", "    if (x >= 0)", 1)
ALREADY = diff("    return 1;", "    return 2;", 7)
CONFLICT = diff("    return 7;", "    return 8;", 11)


def test_patch_that_applies_is_not_in_upstream(upstream):
    assert check_patch(upstream, MISSING) == NOT_IN_UPSTREAM


def test_patch_that_only_applies_in_reverse_is_in_upstream(upstream):
    assert check_patch(upstream, ALREADY) == IN_UPSTREAM


def test_patch_that_applies_neither_way_needs_review(upstream):
    assert check_patch(upstream, CONFLICT) == NEEDS_REVIEW


def test_other_strip_levels_are_tried(upstream):
    no_prefix = diff("    if (x > 0)", "    if (x >= 0)", 1, "src/a.c", "src/a.c")
    two_levels = diff(
        "    if (x > 0)", "    if (x >= 0)", 1, "x/demo-1.0/src/a.c", "y/demo-1.0/src/a.c"
    )
    versioned = diff(
        "    if (x > 0)", "    if (x >= 0)", 1, "demo-1.0.orig/src/a.c", "demo-1.0/src/a.c"
    )
    assert check_patch(upstream, no_prefix) == NOT_IN_UPSTREAM
    assert check_patch(upstream, two_levels) == NOT_IN_UPSTREAM
    assert check_patch(upstream, versioned) == NOT_IN_UPSTREAM


def test_patch_against_a_subdirectory_of_the_upstream_repo(upstream):
    inner = diff("    if (x > 0)", "    if (x >= 0)", 1, "a/a.c", "b/a.c")
    assert check_patch(upstream, inner) == NEEDS_REVIEW
    assert check_patch(upstream, inner, subdir="src") == NOT_IN_UPSTREAM


def test_new_file_patch(upstream):
    def new_file(path: str) -> bytes:
        return f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+PREFIX = /usr/local\n".encode()

    assert check_patch(upstream, new_file("NEWS")) == NOT_IN_UPSTREAM
    assert check_patch(upstream, new_file("Makefile")) == IN_UPSTREAM


def test_garbage_needs_review(upstream):
    assert check_patch(upstream, b"this is not a patch\n") == NEEDS_REVIEW
