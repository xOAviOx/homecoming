"""Stage 2: fetch each package's patches from its distro and store them unchanged."""

from __future__ import annotations

import hashlib
import sqlite3
from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING

import httpx

from homecoming import db
from homecoming.collectors import Collected, CollectError, Collector, default_collectors
from homecoming.gitutil import GitError

if TYPE_CHECKING:
    from homecoming.context import Context

_FAILURES = (CollectError, GitError, httpx.HTTPError, OSError)


def run(
    ctx: Context,
    collectors: Sequence[Collector] | None = None,
    distros: Sequence[str] = (),
    force: bool = False,
) -> dict[str, int]:
    conn = ctx.conn
    stats: Counter[str] = Counter()
    project_ids = [project["id"] for project in ctx.projects()]
    marks = ", ".join("?" * len(project_ids))
    for collector in collectors if collectors is not None else default_collectors():
        if distros and collector.distro not in distros:
            continue
        packages = conn.execute(
            f"SELECT * FROM package WHERE distro = ? AND project_id IN ({marks}) ORDER BY name",
            (collector.distro, *project_ids),
        ).fetchall()
        if not packages:
            continue
        ctx.log(f"collect {collector.distro}: preparing {len(packages)} packages")
        try:
            collector.prepare(ctx, [package["name"] for package in packages])
        except _FAILURES as exc:
            ctx.log(f"collect {collector.distro}: {exc}")
            for package in packages:
                _fail(conn, package["id"], f"{collector.distro} is unavailable: {exc}")
            stats["errors"] += len(packages)
            continue
        for package in packages:
            label = f"collect {collector.distro}/{package['name']}"
            try:
                revision = collector.revision(ctx, package["name"])
                if revision == package["revision"] and not package["error"] and not force:
                    stats["packages_unchanged"] += 1
                    continue
                collected = collector.collect(ctx, package["name"])
            except _FAILURES as exc:
                ctx.log(f"{label}: {exc}")
                _fail(conn, package["id"], str(exc))
                stats["errors"] += 1
                continue
            stats.update(store(conn, package["id"], revision, collected))
            stats["packages_collected"] += 1
            ctx.log(f"{label}: {len(collected.patches)} patches")
    return dict(stats)


def store(
    conn: sqlite3.Connection, package_id: int, revision: str, collected: Collected
) -> Counter[str]:
    """Make the stored patches of one package match what was just collected."""
    stats: Counter[str] = Counter()
    now = db.utcnow()
    existing = {
        row["filename"]: row
        for row in conn.execute(
            "SELECT id, filename, sha256 FROM patch WHERE package_id = ?", (package_id,)
        )
    }
    seen: set[str] = set()
    for position, patch in enumerate(collected.patches):
        if patch.filename in seen:
            continue
        seen.add(patch.filename)
        sha256 = hashlib.sha256(patch.raw).hexdigest()
        old = existing.get(patch.filename)
        if old is None:
            conn.execute(
                "INSERT INTO patch "
                "(package_id, filename, position, sha256, raw, source_url, first_seen) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (package_id, patch.filename, position, sha256, patch.raw, patch.source_url, now),
            )
            stats["patches_added"] += 1
        elif old["sha256"] == sha256:
            conn.execute(
                "UPDATE patch SET position = ?, source_url = ? WHERE id = ?",
                (position, patch.source_url, old["id"]),
            )
        else:
            # New content under an old name: everything derived from it is stale.
            conn.execute(
                "UPDATE patch SET position = ?, sha256 = ?, raw = ?, source_url = ?, "
                "parser_version = 0, upstream_status = NULL, checked_head = NULL WHERE id = ?",
                (position, sha256, patch.raw, patch.source_url, old["id"]),
            )
            stats["patches_changed"] += 1
    gone = [(row["id"],) for filename, row in existing.items() if filename not in seen]
    conn.executemany("DELETE FROM patch WHERE id = ?", gone)
    stats["patches_removed"] += len(gone)
    conn.execute(
        "UPDATE package SET version = ?, revision = ?, source_url = ?, collected_at = ?, "
        "error = NULL WHERE id = ?",
        (collected.version, revision, collected.source_url, now, package_id),
    )
    conn.commit()
    return stats


def _fail(conn: sqlite3.Connection, package_id: int, message: str) -> None:
    conn.execute("UPDATE package SET error = ? WHERE id = ?", (message[:500], package_id))
    conn.commit()
