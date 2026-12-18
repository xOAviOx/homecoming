from datetime import date

from homecoming.rank import Member, is_open_candidate, rank_group
from homecoming.verify import IN_UPSTREAM, NEEDS_REVIEW, NO_DIFF, NOT_IN_UPSTREAM, UNCHECKED

TODAY = date(2026, 12, 15)


def member(patch_id: int, distro: str, status: str = NOT_IN_UPSTREAM, **fields) -> Member:
    defaults = {
        "intent": "unknown",
        "build_only": False,
        "forwarded": "unknown",
        "subject": f"subject {patch_id}",
        "author": "",
        "filename": f"{patch_id}.patch",
        "meta": {},
    }
    return Member(patch_id=patch_id, distro=distro, status=status, **{**defaults, **fields})


def test_single_distro_patch_that_applies():
    ranked = rank_group([member(1, "debian")], TODAY)
    assert (ranked.n_patches, ranked.n_distros, ranked.n_families) == (1, 1, 1)
    assert (ranked.status, ranked.intent, ranked.score) == (NOT_IN_UPSTREAM, "candidate", 25)


def test_each_extra_family_adds_points():
    two = rank_group([member(1, "debian"), member(2, "fedora")], TODAY)
    three = rank_group([member(1, "debian"), member(2, "fedora"), member(3, "gentoo")], TODAY)
    assert (two.n_families, two.score) == (2, 55)
    assert (three.n_families, three.score) == (3, 85)
    assert "2 unrelated distributions made this change (+30)" in two.reasons


def test_two_packages_of_one_distro_are_one_family():
    ranked = rank_group([member(1, "fedora"), member(2, "fedora")], TODAY)
    assert (ranked.n_patches, ranked.n_distros, ranked.n_families, ranked.score) == (2, 1, 1, 25)


def test_bug_link_forwarded_no_and_age_add_points():
    ranked = rank_group(
        [
            member(
                1,
                "debian",
                NEEDS_REVIEW,
                forwarded="no",
                meta={"bug-debian": "https://bugs.debian.org/1", "last-update": "2020-12-15"},
            )
        ],
        TODAY,
    )
    # 10 for the bug, 5 for "Forwarded: no", 10 (the cap) for six years.
    assert ranked.score == 25
    assert "carried since 2020 (+10)" in ranked.reasons


def test_cve_in_the_filename_counts_as_a_bug_link():
    ranked = rank_group([member(1, "alpine", NEEDS_REVIEW, filename="CVE-2024-1234.patch")], TODAY)
    assert ranked.score == 10


def test_mail_style_date_is_understood():
    meta = {"date": "Tue, 15 Dec 2022 10:00:00 +0000"}
    ranked = rank_group([member(1, "fedora", NEEDS_REVIEW, meta=meta)], TODAY)
    assert "carried since 2022 (+8)" in ranked.reasons


def test_any_member_in_upstream_makes_the_group_upstream():
    ranked = rank_group(
        [member(1, "debian", NEEDS_REVIEW), member(2, "fedora", IN_UPSTREAM)], TODAY
    )
    assert (ranked.status, ranked.score) == (IN_UPSTREAM, 0)
    assert ranked.representative_id == 2
    assert not is_open_candidate(ranked.intent, ranked.status)


def test_representative_prefers_a_patch_that_applies_and_names_its_author():
    ranked = rank_group(
        [
            member(1, "debian", NEEDS_REVIEW, author="A <a@example.org>"),
            member(2, "fedora", NOT_IN_UPSTREAM),
            member(3, "gentoo", NOT_IN_UPSTREAM, author="C <c@example.org>", subject="The fix"),
        ],
        TODAY,
    )
    assert (ranked.representative_id, ranked.title) == (3, "The fix")


def test_backport_and_distro_specific_groups_sink():
    backport = rank_group([member(1, "debian", intent="backport"), member(2, "fedora")], TODAY)
    assert (backport.intent, backport.score) == ("backport", 15)
    specific = rank_group([member(1, "debian", intent="distro-specific")], TODAY)
    assert (specific.intent, specific.score) == ("distro-specific", 0)
    build = rank_group([member(1, "gentoo", build_only=True)], TODAY)
    assert (build.intent, build.score) == ("build", 0)
    mixed = rank_group([member(1, "debian", intent="distro-specific"), member(2, "fedora")], TODAY)
    assert mixed.intent == "candidate"


def test_unchecked_and_unreadable_groups():
    unchecked = rank_group([member(1, "debian", UNCHECKED), member(2, "fedora", UNCHECKED)], TODAY)
    assert (unchecked.status, unchecked.score) == (UNCHECKED, 30)
    assert is_open_candidate(unchecked.intent, unchecked.status)
    unreadable = rank_group([member(1, "debian", NO_DIFF, subject="")], TODAY)
    assert (unreadable.status, unreadable.score, unreadable.title) == (NO_DIFF, 0, "1.patch")
