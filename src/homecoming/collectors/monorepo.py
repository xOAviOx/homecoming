"""Alpine and Gentoo: one large git repository holds every package."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from homecoming import gitutil
from homecoming.collectors.base import (
    Collected,
    CollectedPatch,
    CollectError,
    check_name,
    patch_files,
)

if TYPE_CHECKING:
    from homecoming.context import Context

_PKGVER_RE = re.compile(r"^pkgver=[\"']?([^\s\"']+)", re.MULTILINE)
_VERSION_PART_RE = re.compile(r"\d+|[a-z]+")


class MonorepoCollector:
    distro = ""
    url = ""
    # Optional mirror of `url` to fetch from instead: same repository, same objects,
    # friendlier to the network we fetch on. Web links keep pointing at `url`'s host.
    mirror = ""
    ref = "HEAD"

    def __init__(self, url: str | None = None, ref: str | None = None) -> None:
        # An explicitly given url (tests point at a local fixture) is the only source.
        self.mirror = "" if url is not None else self.mirror
        self.url = url or self.url
        self.ref = ref or self.ref
        self._root = Path()
        self._head = ""

    def candidates(self, name: str) -> list[str]:
        """Directories, relative to the repository root, where this package may live."""
        raise NotImplementedError

    def prepare(self, ctx: Context, names: Sequence[str]) -> None:
        self._root = ctx.settings.cache_dir / self.distro
        wanted: set[str] = set()
        for name in names:
            try:
                wanted.update(self.candidates(name))
            except CollectError:
                continue
        self._head = gitutil.sync_shallow(
            self.mirror or self.url, self._root, self.ref, sparse=sorted(wanted)
        )

    def revision(self, ctx: Context, name: str) -> str:
        # The tree id of the package directory changes exactly when something in it does.
        return gitutil.output("rev-parse", f"HEAD:{self._find(name)}", cwd=self._root)

    def _find(self, name: str) -> str:
        for candidate in self.candidates(name):
            if (self._root / candidate).is_dir():
                return candidate
        raise CollectError("package directory not found in the repository")


class AlpineCollector(MonorepoCollector):
    distro = "alpine"
    url = "https://gitlab.alpinelinux.org/alpine/aports.git"
    # gitlab.alpinelinux.org answers HTTP 418 (its anti-bot response) to some cloud IPs —
    # seen from GitHub runners, where it wiped out every Alpine package. Alpine's own org
    # mirrors aports on GitHub with identical commits.
    mirror = "https://github.com/alpinelinux/aports.git"
    web = "https://gitlab.alpinelinux.org/alpine/aports"

    def candidates(self, name: str) -> list[str]:
        check_name(name)
        return [f"{repo}/{name}" for repo in ("main", "community", "testing")]

    def collect(self, ctx: Context, name: str) -> Collected:
        relative = self._find(name)
        directory = self._root / relative
        build_path = directory / "APKBUILD"
        build = (
            build_path.read_text(encoding="utf-8", errors="replace") if build_path.is_file() else ""
        )
        version = match.group(1) if (match := _PKGVER_RE.search(build)) else ""

        def apply_order(path: Path) -> tuple[int, str]:
            position = build.find(path.name)
            return (position if position >= 0 else len(build), path.name)

        collected = Collected(version, f"{self.web}/-/tree/{self._head}/{relative}")
        for path in sorted(patch_files(directory), key=apply_order):
            url = f"{self.web}/-/blob/{self._head}/{relative}/{quote(path.name)}"
            collected.patches.append(CollectedPatch(path.name, path.read_bytes(), url))
        return collected


class GentooCollector(MonorepoCollector):
    distro = "gentoo"
    url = "https://github.com/gentoo/gentoo.git"
    web = "https://github.com/gentoo/gentoo"

    def candidates(self, name: str) -> list[str]:
        return [check_name(name, parts=2)]

    def collect(self, ctx: Context, name: str) -> Collected:
        relative = self._find(name)
        directory = self._root / relative
        files_dir = directory / "files"
        package = name.split("/")[1]
        # Live ebuilds (9999) build from git and say nothing about a released version.
        versions = [
            path.stem.removeprefix(f"{package}-")
            for path in directory.glob("*.ebuild")
            if "9999" not in path.stem
        ]
        version = max(versions, key=_version_key, default="")
        collected = Collected(version, f"{self.web}/tree/{self._head}/{relative}")
        for path in patch_files(files_dir, recursive=True):
            filename = path.relative_to(files_dir).as_posix()
            url = f"{self.web}/blob/{self._head}/{relative}/files/{quote(filename)}"
            collected.patches.append(CollectedPatch(filename, path.read_bytes(), url))
        return collected


def _version_key(version: str) -> list[tuple[int, int | str]]:
    return [
        (0, int(part)) if part.isdigit() else (1, part)
        for part in _VERSION_PART_RE.findall(version)
    ]
