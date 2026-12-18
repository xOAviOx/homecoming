"""Debian: one index file lists every source package; patches live in its debian.tar."""

from __future__ import annotations

import hashlib
import io
import lzma
import re
import tarfile
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import quote

from homecoming.collectors.base import (
    MAX_PATCH_BYTES,
    Collected,
    CollectedPatch,
    CollectError,
    check_name,
)

if TYPE_CHECKING:
    from homecoming.context import Context

MAX_TARBALL_BYTES = 50_000_000
_PACKAGE_RE = re.compile(r"^Package: (\S+)$", re.MULTILINE)
_PATCH_DIR = "debian/patches/"


@dataclass(frozen=True)
class SourceFile:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class SourceEntry:
    package: str
    version: str
    directory: str
    format: str
    files: tuple[SourceFile, ...]


class DebianCollector:
    distro = "debian"

    def __init__(
        self,
        mirror: str = "https://deb.debian.org/debian",
        suite: str = "sid",
        component: str = "main",
    ) -> None:
        self.mirror = mirror.rstrip("/")
        self.suite = suite
        self.component = component
        self._index: dict[str, SourceEntry] = {}

    def prepare(self, ctx: Context, names: Sequence[str]) -> None:
        text = lzma.decompress(self._sources(ctx)).decode("utf-8", "replace")
        self._index = parse_sources(text, set(names))

    def revision(self, ctx: Context, name: str) -> str:
        return self._entry(name).version

    def collect(self, ctx: Context, name: str) -> Collected:
        entry = self._entry(check_name(name))
        collected = Collected(entry.version, f"https://tracker.debian.org/pkg/{name}")
        tarball = next((f for f in entry.files if ".debian.tar." in f.name), None)
        if tarball is None:
            if "native" in entry.format:
                return collected
            raise CollectError(f"source format {entry.format!r} keeps patches in a way we skip")
        if tarball.size > MAX_TARBALL_BYTES:
            raise CollectError(f"{tarball.name} is {tarball.size} bytes, over the limit")
        response = ctx.http.get(f"{self.mirror}/{entry.directory}/{tarball.name}")
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != tarball.sha256:
            raise CollectError(f"{tarball.name}: checksum does not match the Sources index")
        base = f"https://sources.debian.org/src/{name}/{quote(entry.version)}/debian/patches"
        collected.patches = [
            CollectedPatch(filename, raw, f"{base}/{quote(filename)}/")
            for filename, raw in read_patches(response.content)
        ]
        return collected

    def _entry(self, name: str) -> SourceEntry:
        try:
            return self._index[name]
        except KeyError:
            raise CollectError(f"not in Debian {self.suite}/{self.component}") from None

    def _sources(self, ctx: Context) -> bytes:
        url = f"{self.mirror}/dists/{self.suite}/{self.component}/source/Sources.xz"
        path = ctx.settings.cache_dir / "debian" / f"Sources-{self.suite}-{self.component}.xz"
        etag_path = path.with_suffix(".etag")
        headers = {}
        if path.exists() and etag_path.exists():
            headers["If-None-Match"] = etag_path.read_text(encoding="utf-8").strip()
        response = ctx.http.get(url, headers=headers)
        if response.status_code == 304:
            return path.read_bytes()
        response.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
        if etag := response.headers.get("ETag"):
            etag_path.write_text(etag, encoding="utf-8")
        else:
            etag_path.unlink(missing_ok=True)
        return response.content


def parse_sources(text: str, wanted: set[str]) -> dict[str, SourceEntry]:
    """Read the wanted packages out of a Sources index, keeping the newest version of each."""
    entries: dict[str, SourceEntry] = {}
    for stanza in text.split("\n\n"):
        match = _PACKAGE_RE.search(stanza)
        if not match or match.group(1) not in wanted:
            continue
        fields = _fields(stanza)
        files = tuple(
            SourceFile(name=parts[2], size=int(parts[1]), sha256=parts[0])
            for line in fields.get("Checksums-Sha256", "").splitlines()
            if len(parts := line.split()) == 3
        )
        entry = SourceEntry(
            package=match.group(1),
            version=fields.get("Version", ""),
            directory=fields.get("Directory", ""),
            format=fields.get("Format", "1.0"),
            files=files,
        )
        known = entries.get(entry.package)
        if known is None or compare_versions(entry.version, known.version) > 0:
            entries[entry.package] = entry
    return entries


def _fields(stanza: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    key = ""
    for line in stanza.splitlines():
        if line[:1] in (" ", "\t"):
            if key:
                fields[key] += "\n" + line.strip()
        elif ":" in line:
            key, _, value = line.partition(":")
            fields[key] = value.strip()
    return fields


def read_patches(tarball: bytes) -> list[tuple[str, bytes]]:
    """Return (name, content) for each patch in debian/patches/series, in apply order.

    Nothing is extracted to disk, so a hostile archive cannot write outside it.
    """
    files: dict[str, bytes] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:*") as archive:
            for member in archive:
                name = member.name.removeprefix("./")
                if not (member.isfile() and name.startswith(_PATCH_DIR)):
                    continue
                if member.size <= MAX_PATCH_BYTES and (handle := archive.extractfile(member)):
                    files[name.removeprefix(_PATCH_DIR)] = handle.read()
    except (tarfile.TarError, lzma.LZMAError, EOFError) as exc:
        raise CollectError(f"cannot read debian tarball: {exc}") from exc
    patches: list[tuple[str, bytes]] = []
    for line in files.get("series", b"").decode("utf-8", "replace").splitlines():
        words = line.split("#", 1)[0].split()
        if words and words[0] in files and words[0] != "series":
            patches.append((words[0], files[words[0]]))
    return patches


def compare_versions(a: str, b: str) -> int:
    """Compare two Debian version strings (Debian Policy 5.6.12). Negative when a < b."""
    epoch_a, upstream_a, revision_a = _split_version(a)
    epoch_b, upstream_b, revision_b = _split_version(b)
    if epoch_a != epoch_b:
        return -1 if epoch_a < epoch_b else 1
    return _compare_part(upstream_a, upstream_b) or _compare_part(revision_a, revision_b)


def _split_version(version: str) -> tuple[int, str, str]:
    epoch, sep, rest = version.partition(":")
    if not sep or not epoch.isdigit():
        epoch, rest = "0", version
    upstream, _, revision = rest.rpartition("-") if "-" in rest else (rest, "", "")
    return int(epoch), upstream, revision


def _order(char: str) -> int:
    if char == "~":
        return -1
    return ord(char) if char.isalpha() else ord(char) + 256


def _compare_part(a: str, b: str) -> int:
    i = j = 0
    while i < len(a) or j < len(b):
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            order_a = _order(a[i]) if i < len(a) and not a[i].isdigit() else 0
            order_b = _order(b[j]) if j < len(b) and not b[j].isdigit() else 0
            if order_a != order_b:
                return -1 if order_a < order_b else 1
            i += 1
            j += 1
        start_i, start_j = i, j
        while i < len(a) and a[i].isdigit():
            i += 1
        while j < len(b) and b[j].isdigit():
            j += 1
        number_a, number_b = int(a[start_i:i] or 0), int(b[start_j:j] or 0)
        if number_a != number_b:
            return -1 if number_a < number_b else 1
    return 0
