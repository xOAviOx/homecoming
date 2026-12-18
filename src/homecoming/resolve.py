"""Stage 1: ask Repology which package each distro uses for a project."""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

import httpx

from homecoming.config import ProjectSpec
from homecoming.distros import DISTROS

if TYPE_CHECKING:
    from homecoming.context import Context

REPOLOGY_URL = "https://repology.org/api/v1/project/{name}"
CACHE_SECONDS = 7 * 24 * 3600
# Repology asks for at most one request per second.
MIN_INTERVAL = 1.2


def package_names(entries: list[dict], spec: ProjectSpec) -> dict[str, list[str]]:
    """Pick the source package names per distro out of Repology's answer for one project."""
    by_repo = {distro.repology_repo: distro.name for distro in DISTROS.values()}
    current: dict[str, set[str]] = {name: set() for name in DISTROS}
    legacy: dict[str, set[str]] = {name: set() for name in DISTROS}
    for entry in entries:
        distro = by_repo.get(entry.get("repo", ""))
        name = entry.get("srcname")
        if distro and isinstance(name, str) and name:
            (legacy if entry.get("status") == "legacy" else current)[distro].add(name)

    result: dict[str, list[str]] = {}
    for distro in DISTROS:
        if distro in spec.packages:
            names = set(spec.packages[distro])
        else:
            # A distro often keeps old major versions around as separate packages
            # (libpng12 next to libpng). Their patches target code upstream left behind.
            # mingw-* is the Windows cross-build copy (Fedora): its patches serve a
            # platform upstream does not ship, so they are skipped unless named in
            # packages above.
            names = _native(current[distro]) or _native(legacy[distro])
        result[distro] = sorted(names - set(spec.exclude.get(distro, ())))
    return result


def _native(names: set[str]) -> set[str]:
    return {name for name in names if not name.startswith("mingw-")}


def fetch(ctx: Context, name: str, refresh: bool = False) -> list[dict]:
    cache = ctx.settings.cache_dir / "repology" / f"{quote(name, safe='')}.json"
    if not refresh and _is_fresh(cache):
        return json.loads(cache.read_text(encoding="utf-8"))
    response = ctx.http.get(REPOLOGY_URL.format(name=quote(name, safe="")))
    time.sleep(MIN_INTERVAL)
    response.raise_for_status()
    entries = response.json()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(entries), encoding="utf-8")
    return entries


def _is_fresh(cache: Path) -> bool:
    return cache.exists() and time.time() - cache.stat().st_mtime < CACHE_SECONDS


def run(ctx: Context, refresh: bool = False) -> dict[str, int]:
    conn = ctx.conn
    stats: Counter[str] = Counter()
    for project in ctx.projects():
        try:
            entries = fetch(ctx, project["name"], refresh)
        except (httpx.HTTPError, ValueError) as exc:
            ctx.log(f"resolve {project['name']}: {exc}")
            stats["errors"] += 1
            continue
        names = package_names(entries, ctx.specs[project["name"]])
        for distro, packages in names.items():
            conn.executemany(
                "INSERT OR IGNORE INTO package (project_id, distro, name) VALUES (?, ?, ?)",
                [(project["id"], distro, package) for package in packages],
            )
            if packages:
                marks = ", ".join("?" * len(packages))
                conn.execute(
                    f"DELETE FROM package WHERE project_id = ? AND distro = ? "
                    f"AND name NOT IN ({marks})",
                    (project["id"], distro, *packages),
                )
            else:
                # An empty list must still delete stale rows; NOT IN () is not valid SQL.
                conn.execute(
                    "DELETE FROM package WHERE project_id = ? AND distro = ?",
                    (project["id"], distro),
                )
            stats["packages"] += len(packages)
            if not packages:
                stats["projects_missing_a_distro"] += 1
        conn.commit()
        stats["projects"] += 1
        ctx.log(
            f"resolve {project['name']}: "
            + "; ".join(f"{distro}={','.join(pkgs) or '-'}" for distro, pkgs in names.items())
        )
    return dict(stats)
