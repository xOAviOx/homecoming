"""The distributions Homecoming reads."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Distro:
    name: str
    label: str
    # Distros that copy patches from each other share a family. Ranking counts families,
    # not distros, so a derivative never looks like independent evidence.
    family: str
    repology_repo: str


DISTROS: dict[str, Distro] = {
    distro.name: distro
    for distro in (
        Distro("debian", "Debian", "debian", "debian_unstable"),
        Distro("fedora", "Fedora", "fedora", "fedora_rawhide"),
        Distro("alpine", "Alpine", "alpine", "alpine_edge"),
        Distro("gentoo", "Gentoo", "gentoo", "gentoo"),
    )
}
