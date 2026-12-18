"""What a collector is: the code that knows where one distro keeps its patches."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from homecoming.context import Context

MAX_PATCH_BYTES = 2_000_000
PATCH_SUFFIXES = (".patch", ".diff")

_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+._-]*")


class CollectError(Exception):
    """One package could not be collected. The message is stored and shown to users."""


@dataclass(frozen=True)
class CollectedPatch:
    filename: str
    raw: bytes
    source_url: str


@dataclass
class Collected:
    version: str
    source_url: str
    patches: list[CollectedPatch] = field(default_factory=list)


class Collector(Protocol):
    distro: str

    def prepare(self, ctx: Context, names: Sequence[str]) -> None:
        """Do the work shared by all packages: download an index or sync a monorepo."""

    def revision(self, ctx: Context, name: str) -> str:
        """Return a cheap token that changes whenever the package's patches may have."""

    def collect(self, ctx: Context, name: str) -> Collected:
        """Return the patches the distro applies to this package, in apply order."""


def check_name(name: str, parts: int = 1) -> str:
    """Reject package names that could escape a directory or a URL path.

    Names come from Repology, which is outside data.
    """
    pieces = name.split("/")
    if len(pieces) != parts or not all(_NAME_RE.fullmatch(piece) for piece in pieces):
        raise CollectError(f"refusing unusual package name {name!r}")
    return name


def patch_files(directory: Path, recursive: bool = False) -> list[Path]:
    """Patch files in a checked-out directory. Symlinks are skipped: they could point anywhere."""
    if not directory.is_dir():
        return []
    paths = directory.rglob("*") if recursive else directory.iterdir()
    return sorted(
        path
        for path in paths
        if path.name.endswith(PATCH_SUFFIXES)
        and not path.is_symlink()
        and path.is_file()
        and path.stat().st_size <= MAX_PATCH_BYTES
    )
