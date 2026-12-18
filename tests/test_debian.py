import hashlib
import io
import lzma
import tarfile

import httpx
import pytest

from homecoming.collectors.base import CollectError
from homecoming.collectors.debian import (
    DebianCollector,
    compare_versions,
    parse_sources,
    read_patches,
)

PATCH_A = b"--- a/f.c\n+++ b/f.c\n@@ -1 +1 @@\n-old\n+new\n"
PATCH_B = b"--- a/g.c\n+++ b/g.c\n@@ -1 +1 @@\n-one\n+two\n"


def debian_tarball(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:xz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


TARBALL = debian_tarball(
    {
        "debian/control": b"Source: demo\n",
        "debian/patches/series": b"# a comment\nb.patch -p1\n\na.patch\nmissing.patch\n",
        "debian/patches/a.patch": PATCH_A,
        "debian/patches/b.patch": PATCH_B,
        "debian/patches/unused.patch": b"not listed in series\n",
    }
)


def sources_index(version: str = "1.0-1", fmt: str = "3.0 (quilt)") -> str:
    name = f"demo_{version}.debian.tar.xz"
    return (
        "Package: other\nVersion: 9\nDirectory: pool/main/o/other\n\n"
        f"Package: demo\nBinary: demo\nVersion: {version}\nFormat: {fmt}\n"
        "Directory: pool/main/d/demo\n"
        "Checksums-Sha256:\n"
        f" {'0' * 64} 100 demo_1.0.orig.tar.xz\n"
        f" {hashlib.sha256(TARBALL).hexdigest()} {len(TARBALL)} {name}\n"
        "Files:\n"
        f" {'0' * 32} 100 demo_1.0.orig.tar.xz\n"
    )


@pytest.mark.parametrize(
    ("older", "newer"),
    [
        ("1.0-1", "1.0-2"),
        ("1.9", "1.10"),
        ("1.0~rc1", "1.0"),
        ("1.0", "1.0+dfsg"),
        ("1.0", "1.0-1"),
        ("2.0", "1:1.0"),
        ("1.0a", "1.0b"),
        ("1.0-1", "1.0-1+b1"),
    ],
)
def test_compare_versions(older, newer):
    assert compare_versions(older, newer) < 0
    assert compare_versions(newer, older) > 0
    assert compare_versions(older, older) == 0


def test_parse_sources_keeps_the_newest_wanted_package():
    text = sources_index("1.0-1") + "\n" + sources_index("1.0-3") + "\n" + sources_index("1.0-2")
    entries = parse_sources(text, {"demo"})
    assert list(entries) == ["demo"]
    entry = entries["demo"]
    assert (entry.version, entry.directory, entry.format) == (
        "1.0-3",
        "pool/main/d/demo",
        "3.0 (quilt)",
    )
    assert [f.name for f in entry.files] == ["demo_1.0.orig.tar.xz", "demo_1.0-3.debian.tar.xz"]


def test_read_patches_follows_series_order():
    assert read_patches(TARBALL) == [("b.patch", PATCH_B), ("a.patch", PATCH_A)]


def test_read_patches_without_a_series_file():
    assert read_patches(debian_tarball({"debian/control": b"Source: demo\n"})) == []


def test_read_patches_rejects_garbage():
    with pytest.raises(CollectError):
        read_patches(b"this is not a tarball")


def serve(ctx, index: str, tarball: bytes = TARBALL) -> list[str]:
    """Point ctx.http at a fake Debian mirror and return the list of paths it was asked for."""
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if request.url.path.endswith("/Sources.xz"):
            if request.headers.get("If-None-Match") == '"v1"':
                return httpx.Response(304)
            return httpx.Response(
                200, content=lzma.compress(index.encode()), headers={"ETag": '"v1"'}
            )
        if request.url.path.endswith(".debian.tar.xz"):
            return httpx.Response(200, content=tarball)
        return httpx.Response(404)

    ctx.http = httpx.Client(transport=httpx.MockTransport(handler))
    return requests


def test_collect_downloads_and_reads_the_debian_tarball(ctx):
    requests = serve(ctx, sources_index())
    collector = DebianCollector(mirror="https://mirror.test/debian")
    collector.prepare(ctx, ["demo"])
    assert collector.revision(ctx, "demo") == "1.0-1"
    collected = collector.collect(ctx, "demo")
    assert collected.version == "1.0-1"
    assert [(p.filename, p.raw) for p in collected.patches] == [
        ("b.patch", PATCH_B),
        ("a.patch", PATCH_A),
    ]
    assert collected.patches[0].source_url == (
        "https://sources.debian.org/src/demo/1.0-1/debian/patches/b.patch/"
    )
    assert requests == [
        "/debian/dists/sid/main/source/Sources.xz",
        "/debian/pool/main/d/demo/demo_1.0-1.debian.tar.xz",
    ]

    # A second run sends the ETag, gets "not modified" and reads the cached index.
    collector.prepare(ctx, ["demo"])
    assert collector.revision(ctx, "demo") == "1.0-1"


def test_collect_refuses_a_tarball_with_the_wrong_checksum(ctx):
    serve(ctx, sources_index(), tarball=debian_tarball({"debian/control": b"tampered\n"}))
    collector = DebianCollector(mirror="https://mirror.test/debian")
    collector.prepare(ctx, ["demo"])
    with pytest.raises(CollectError, match="checksum"):
        collector.collect(ctx, "demo")


def test_package_missing_from_the_index(ctx):
    serve(ctx, sources_index())
    collector = DebianCollector(mirror="https://mirror.test/debian")
    collector.prepare(ctx, ["demo", "absent"])
    with pytest.raises(CollectError, match="not in Debian"):
        collector.revision(ctx, "absent")
