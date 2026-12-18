import httpx

from homecoming.config import ProjectSpec
from homecoming.resolve import package_names, run

# Shaped like Repology's real answer for libpng: one project, many rows per distro.
ENTRIES = [
    {"repo": "debian_unstable", "srcname": "libpng1.6", "status": "newest"},
    {"repo": "debian_unstable", "srcname": "libpng1.6", "status": "newest"},
    {"repo": "fedora_rawhide", "srcname": "libpng", "status": "newest"},
    {"repo": "fedora_rawhide", "srcname": "mingw-libpng", "status": "outdated"},
    {"repo": "fedora_rawhide", "srcname": "libpng12", "status": "legacy"},
    {"repo": "fedora_rawhide", "srcname": "libpng15", "status": "legacy"},
    {"repo": "alpine_edge", "srcname": "libpng", "binname": "libpng", "status": "newest"},
    {"repo": "alpine_edge", "srcname": "libpng", "binname": "libpng-dev", "status": "newest"},
    {"repo": "gentoo", "srcname": "media-libs/libpng", "status": "newest"},
    {"repo": "gentoo", "srcname": "media-libs/libpng-compat", "status": "legacy"},
    {"repo": "arch", "srcname": "libpng", "status": "newest"},
    {"repo": "debian_unstable", "status": "newest"},
]


def spec(**overrides) -> ProjectSpec:
    return ProjectSpec(name="libpng", upstream="https://example.org/libpng.git", **overrides)


def test_one_name_per_distro_without_legacy_or_unknown_repos():
    assert package_names(ENTRIES, spec()) == {
        "debian": ["libpng1.6"],
        "fedora": ["libpng"],
        "alpine": ["libpng"],
        "gentoo": ["media-libs/libpng"],
    }


def test_exclude_drops_a_wrong_mapping():
    names = package_names(ENTRIES, spec(exclude={"gentoo": ("media-libs/libpng",)}))
    assert names["gentoo"] == []


def test_mingw_cross_build_is_skipped_but_can_be_named():
    assert package_names(ENTRIES, spec())["fedora"] == ["libpng"]
    named = package_names(ENTRIES, spec(packages={"fedora": ("mingw-libpng",)}))
    assert named["fedora"] == ["mingw-libpng"]


def test_packages_override_replaces_repology():
    names = package_names(ENTRIES, spec(packages={"debian": ("libpng-custom",)}))
    assert names["debian"] == ["libpng-custom"]
    assert names["alpine"] == ["libpng"]


def test_legacy_package_is_used_when_the_distro_has_nothing_newer():
    entries = [{"repo": "fedora_rawhide", "srcname": "old", "status": "legacy"}]
    assert package_names(entries, spec())["fedora"] == ["old"]


def test_distro_without_the_project_gets_an_empty_list():
    assert package_names([], spec()) == {"debian": [], "fedora": [], "alpine": [], "gentoo": []}


def test_run_creates_and_prunes_package_rows(ctx):
    project_id = ctx.projects()[0]["id"]
    ctx.conn.execute(
        "INSERT INTO package (project_id, distro, name) VALUES (?, 'gentoo', 'gone')", (project_id,)
    )
    ctx.conn.commit()
    ctx.http = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json=[
                    {"repo": "debian_unstable", "srcname": "demo", "status": "newest"},
                    {"repo": "fedora_rawhide", "srcname": "mingw-demo", "status": "newest"},
                ],
            )
        )
    )

    stats = run(ctx)

    rows = {
        (row["distro"], row["name"]) for row in ctx.conn.execute("SELECT distro, name FROM package")
    }
    # The gentoo row is gone even though gentoo ended up with an empty list, and the
    # mingw- mapping is not turned into a package.
    assert rows == {("debian", "demo")}
    assert stats["projects_missing_a_distro"] == 3
