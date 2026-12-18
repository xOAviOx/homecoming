"""Fedora: one small git repository per package; the spec file names the patches."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING
from urllib.parse import quote

from homecoming import gitutil
from homecoming.collectors.base import (
    MAX_PATCH_BYTES,
    Collected,
    CollectedPatch,
    CollectError,
    check_name,
)

if TYPE_CHECKING:
    from homecoming.context import Context

_PATCH_RE = re.compile(r"^Patch\d*\s*:\s*(\S+)", re.IGNORECASE | re.MULTILINE)
_TAG_RE = re.compile(r"^(Name|Version)\s*:\s*(\S+)", re.IGNORECASE | re.MULTILINE)
_DEFINE_RE = re.compile(r"^%(?:global|define)\s+(\w+)\s+(\S+)\s*$", re.MULTILINE)
_MACRO_RE = re.compile(r"%\{\??(\w+)\}|%(\w+)")


class FedoraCollector:
    distro = "fedora"

    def __init__(
        self, base_url: str = "https://src.fedoraproject.org/rpms", branch: str = "rawhide"
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.branch = branch

    def prepare(self, ctx: Context, names: Sequence[str]) -> None:
        pass

    def revision(self, ctx: Context, name: str) -> str:
        try:
            head = gitutil.ls_remote(self._url(name), f"refs/heads/{self.branch}")
        except gitutil.GitError as exc:
            raise CollectError(f"cannot reach the package repository: {exc}") from exc
        if head is None:
            raise CollectError(f"no {self.branch} branch")
        return head

    def collect(self, ctx: Context, name: str) -> Collected:
        checkout = ctx.settings.cache_dir / "fedora" / check_name(name)
        head = gitutil.sync_shallow(self._url(name), checkout, self.branch)
        if (checkout / "dead.package").is_file():
            raise CollectError(
                f"retired from Fedora {self.branch}; the repository holds only dead.package"
            )
        spec_path = checkout / f"{name}.spec"
        if not spec_path.is_file():
            raise CollectError(f"no {name}.spec in the repository")
        version, filenames = spec_patches(spec_path.read_text(encoding="utf-8", errors="replace"))
        web = f"{self.base_url}/{name}"
        collected = Collected(version, f"{web}/tree/{self.branch}")
        for filename in filenames:
            path = checkout / filename
            # Patch lines can point at files that only exist after downloading a tarball.
            if path.is_symlink() or not path.is_file():
                continue
            if path.stat().st_size <= MAX_PATCH_BYTES:
                url = f"{web}/blob/{head}/f/{quote(filename)}"
                collected.patches.append(CollectedPatch(filename, path.read_bytes(), url))
        return collected

    def _url(self, name: str) -> str:
        return f"{self.base_url}/{check_name(name)}.git"


def spec_patches(spec: str) -> tuple[str, list[str]]:
    """Return (version, patch file names in order) from an RPM spec file."""
    macros = {name: value for name, value in _DEFINE_RE.findall(spec)}
    for tag, value in _TAG_RE.findall(spec):
        macros.setdefault(tag.lower(), value)

    def expand(text: str) -> str:
        for _ in range(5):
            expanded = _MACRO_RE.sub(
                lambda match: macros.get(match.group(1) or match.group(2), match.group(0)), text
            )
            if expanded == text:
                break
            text = expanded
        return text

    names: list[str] = []
    for value in _PATCH_RE.findall(spec):
        name = expand(value).rsplit("/", 1)[-1]
        if "%" not in name and name not in names:
            names.append(name)
    return expand(macros.get("version", "")), names
