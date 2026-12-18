"""Collectors that read git repositories, run against small local repositories."""

import pytest

from homecoming import gitutil
from homecoming.collectors.base import CollectError, check_name
from homecoming.collectors.fedora import FedoraCollector, spec_patches
from homecoming.collectors.monorepo import AlpineCollector, GentooCollector

PATCH = "--- a/f.c\n+++ b/f.c\n@@ -1 +1 @@\n-old\n+new\n"

SPEC = """\
%global base_ver 1.3
%define patchdir fixes
Name:           zlib
Version:        %{base_ver}.1
Release:        1%{?dist}
Source0:        https://example.org/zlib-%{version}.tar.xz
Patch0:         %{name}-%{version}-second.patch
Patch:          first.patch
#Patch9:        disabled.patch
Patch12:        https://example.org/downloads/remote.patch
Patch13:        %{undefined_macro}-thing.patch
Patch14:        first.patch

%description
Not a real package.
"""


def test_spec_patches_expands_macros_and_keeps_order():
    version, names = spec_patches(SPEC)
    assert version == "1.3.1"
    assert names == ["zlib-1.3.1-second.patch", "first.patch", "remote.patch"]


@pytest.mark.parametrize("name", ["../etc", "a/b", "", "-rf", "a b", "a;b"])
def test_check_name_rejects_names_that_could_escape(name):
    with pytest.raises(CollectError):
        check_name(name)


def test_check_name_accepts_real_package_names():
    assert check_name("libpng1.6") == "libpng1.6"
    assert check_name("gtk+") == "gtk+"
    assert check_name("media-libs/libpng", parts=2) == "media-libs/libpng"


def test_fedora_collects_the_patches_named_in_the_spec(ctx, tmp_path, make_repo):
    source = make_repo(
        tmp_path / "rpms" / "zlib.git",
        {
            "zlib.spec": SPEC,
            "first.patch": PATCH,
            "zlib-1.3.1-second.patch": PATCH + "\n",
            "stale.patch": PATCH,
            "sources": "SHA512 (zlib-1.3.1.tar.xz) = 00\n",
        },
        branch="rawhide",
    )
    collector = FedoraCollector(base_url=(tmp_path / "rpms").as_uri())
    collector.prepare(ctx, ["zlib"])
    head = gitutil.output("rev-parse", "HEAD", cwd=source)
    assert collector.revision(ctx, "zlib") == head

    collected = collector.collect(ctx, "zlib")
    assert collected.version == "1.3.1"
    # remote.patch is named in the spec but is not in the repository; stale.patch is the reverse.
    assert [p.filename for p in collected.patches] == ["zlib-1.3.1-second.patch", "first.patch"]
    assert collected.patches[1].raw == PATCH.encode()
    assert collected.patches[1].source_url.endswith(f"/zlib/blob/{head}/f/first.patch")

    make_repo(source, {"first.patch": None, "zlib.spec": SPEC}, branch="rawhide")
    assert collector.revision(ctx, "zlib") != head
    assert [p.filename for p in collector.collect(ctx, "zlib").patches] == [
        "zlib-1.3.1-second.patch"
    ]


def test_fedora_package_without_the_branch(ctx, tmp_path, make_repo):
    make_repo(tmp_path / "rpms" / "zlib.git", {"zlib.spec": SPEC}, branch="main")
    collector = FedoraCollector(base_url=(tmp_path / "rpms").as_uri())
    with pytest.raises(CollectError, match="no rawhide branch"):
        collector.revision(ctx, "zlib")


def test_fedora_package_that_does_not_exist(ctx, tmp_path):
    collector = FedoraCollector(base_url=(tmp_path / "rpms").as_uri())
    with pytest.raises(CollectError, match="cannot reach"):
        collector.revision(ctx, "nothing")


def test_fedora_retired_package_says_so(ctx, tmp_path, make_repo):
    make_repo(
        tmp_path / "rpms" / "gone.git",
        {"dead.package": "obsoleted by zlib-ng\n"},
        branch="rawhide",
    )
    collector = FedoraCollector(base_url=(tmp_path / "rpms").as_uri())
    with pytest.raises(CollectError, match="retired"):
        collector.collect(ctx, "gone")


APKBUILD = """\
pkgname=zlib
pkgver=1.3.1
source="https://example.org/zlib-$pkgver.tar.gz
	z-second.patch
	a-first.patch
	"
"""


def test_alpine_reads_only_the_wanted_package(ctx, tmp_path, make_repo):
    source = make_repo(
        tmp_path / "aports",
        {
            "main/zlib/APKBUILD": APKBUILD,
            "main/zlib/a-first.patch": PATCH,
            "main/zlib/z-second.patch": PATCH + "\n",
            "main/zlib/README": "not a patch\n",
            "community/jq/APKBUILD": "pkgname=jq\npkgver='1.7'\n",
            "community/jq/fix.patch": PATCH,
            "main/unwanted/APKBUILD": "pkgname=unwanted\n",
            "main/unwanted/big.patch": PATCH,
        },
        symlinks={"main/zlib/evil.patch": "/etc/passwd"},
    )
    collector = AlpineCollector(url=source.as_uri())
    collector.prepare(ctx, ["zlib", "jq", "absent", "../escape"])
    checkout = ctx.settings.cache_dir / "alpine"
    assert (checkout / "main/zlib/APKBUILD").is_file()
    assert not (checkout / "main/unwanted").exists()

    zlib = collector.collect(ctx, "zlib")
    assert zlib.version == "1.3.1"
    # APKBUILD order, not alphabetical order; the symlink is not followed.
    assert [p.filename for p in zlib.patches] == ["z-second.patch", "a-first.patch"]
    assert "/-/blob/" in zlib.patches[0].source_url
    assert zlib.patches[0].source_url.endswith("/main/zlib/z-second.patch")

    jq = collector.collect(ctx, "jq")
    assert (jq.version, [p.filename for p in jq.patches]) == ("1.7", ["fix.patch"])

    for missing in ("absent", "../escape"):
        with pytest.raises(CollectError):
            collector.revision(ctx, missing)


def test_alpine_fetches_from_the_mirror_by_default(ctx, tmp_path, make_repo):
    source = make_repo(
        tmp_path / "mirror", {"main/zlib/APKBUILD": APKBUILD, "main/zlib/fix.patch": PATCH}
    )
    collector = AlpineCollector()
    assert collector.mirror == "https://github.com/alpinelinux/aports.git"
    # An explicit url (a local fixture) is fetched from directly, with no mirror.
    assert AlpineCollector(url=source.as_uri()).mirror == ""
    collector.mirror = source.as_uri()
    collector.prepare(ctx, ["zlib"])
    assert [p.filename for p in collector.collect(ctx, "zlib").patches] == ["fix.patch"]


def test_monorepo_revision_changes_only_when_the_package_does(ctx, tmp_path, make_repo):
    source = make_repo(
        tmp_path / "aports",
        {"main/zlib/APKBUILD": APKBUILD, "main/jq/APKBUILD": "pkgver=1.7\n"},
    )
    collector = AlpineCollector(url=source.as_uri())
    collector.prepare(ctx, ["zlib", "jq"])
    zlib, jq = collector.revision(ctx, "zlib"), collector.revision(ctx, "jq")

    make_repo(source, {"main/jq/new.patch": PATCH})
    collector.prepare(ctx, ["zlib", "jq"])
    assert collector.revision(ctx, "zlib") == zlib
    assert collector.revision(ctx, "jq") != jq
    assert [p.filename for p in collector.collect(ctx, "jq").patches] == ["new.patch"]


def test_gentoo_reads_the_files_directory(ctx, tmp_path, make_repo):
    source = make_repo(
        tmp_path / "gentoo",
        {
            "sys-libs/zlib/zlib-1.3.ebuild": "EAPI=8\n",
            "sys-libs/zlib/zlib-1.3.1-r1.ebuild": "EAPI=8\n",
            "sys-libs/zlib/zlib-9999.ebuild": "EAPI=8\n",
            "sys-libs/zlib/files/zlib-1.3-fix.patch": PATCH,
            "sys-libs/zlib/files/1.3.1/nested.patch": PATCH + "\n",
            "sys-libs/zlib/files/notes.txt": "not a patch\n",
            "sys-libs/other/files/other.patch": PATCH,
        },
    )
    collector = GentooCollector(url=source.as_uri())
    collector.prepare(ctx, ["sys-libs/zlib"])
    collected = collector.collect(ctx, "sys-libs/zlib")
    assert collected.version == "1.3.1-r1"
    assert [p.filename for p in collected.patches] == ["1.3.1/nested.patch", "zlib-1.3-fix.patch"]
    assert collected.patches[1].source_url.endswith("/sys-libs/zlib/files/zlib-1.3-fix.patch")
    with pytest.raises(CollectError):
        collector.revision(ctx, "zlib")
