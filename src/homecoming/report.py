"""Read-only views of the database, shared by the terminal commands and the site."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection

from homecoming.distros import DISTROS
from homecoming.rank import is_open_candidate
from homecoming.verify import IN_UPSTREAM, NEEDS_REVIEW, NO_DIFF, NOT_IN_UPSTREAM, UNCHECKED

STATUS_LABELS = {
    NOT_IN_UPSTREAM: "Missing upstream",
    IN_UPSTREAM: "Already upstream",
    NEEDS_REVIEW: "Needs review",
    UNCHECKED: "Not checked",
    NO_DIFF: "No diff",
}
INTENT_LABELS = {
    "candidate": "Likely fix",
    "backport": "Taken from upstream",
    "distro-specific": "Distro-specific",
    "build": "Build setup only",
}

# The three lists a reader can ask for.
VIEW_CANDIDATE = "candidate"
VIEW_UPSTREAM = "upstream"
VIEW_OTHER = "other"

_GROUPS = """
SELECT patch_group.*, project.name AS project, project.upstream_repo, project.upstream_head
FROM patch_group JOIN project ON project.id = patch_group.project_id
WHERE patch_group.status IS NOT NULL
ORDER BY patch_group.score DESC, patch_group.n_families DESC, project.name, patch_group.key
"""
_MEMBERS = """
SELECT group_member.group_id, patch.id, patch.filename, patch.source_url, patch.author,
       patch.subject, patch.forwarded, patch.intent, patch.upstream_status,
       patch.lines_added, patch.lines_removed,
       package.distro, package.name AS package, package.version,
       package.source_url AS package_url
FROM group_member
JOIN patch ON patch.id = group_member.patch_id
JOIN package ON package.id = patch.package_id
ORDER BY package.distro, package.name, patch.position
"""


def view_of(intent: str, status: str) -> str:
    if status == IN_UPSTREAM:
        return VIEW_UPSTREAM
    return VIEW_CANDIDATE if is_open_candidate(intent, status) else VIEW_OTHER


def load_groups(conn: sqlite3.Connection, projects: Collection[str] = ()) -> list[dict]:
    """Every ranked group with its members, best score first."""
    groups: dict[int, dict] = {}
    for row in conn.execute(_GROUPS):
        if projects and row["project"] not in projects:
            continue
        groups[row["id"]] = {
            "project": row["project"],
            "key": row["key"],
            "title": row["title"] or "(no title)",
            "score": int(row["score"] or 0),
            "reasons": json.loads(row["reasons"] or "[]"),
            "status": row["status"],
            "intent": row["intent"],
            "view": view_of(row["intent"], row["status"]),
            "n_patches": row["n_patches"],
            "n_distros": row["n_distros"],
            "n_families": row["n_families"],
            "representative_id": row["representative_id"],
            "upstream_repo": row["upstream_repo"],
            "upstream_head": row["upstream_head"] or "",
            "url": f"g/{row['project']}/{row['key']}.html",
            "members": [],
            "related": [],
        }
    group_of_patch: dict[int, dict] = {}
    for row in conn.execute(_MEMBERS):
        group = groups.get(row["group_id"])
        if group is None:
            continue
        group_of_patch[row["id"]] = group
        group["members"].append(
            {
                "distro": row["distro"],
                "distro_label": DISTROS[row["distro"]].label
                if row["distro"] in DISTROS
                else row["distro"],
                "package": row["package"],
                "version": row["version"] or "",
                "package_url": row["package_url"] or "",
                "filename": row["filename"],
                "source_url": row["source_url"] or "",
                "author": row["author"] or "",
                "subject": row["subject"] or "",
                "forwarded": row["forwarded"] or "unknown",
                "status": row["upstream_status"] or UNCHECKED,
                "lines_added": row["lines_added"] or 0,
                "lines_removed": row["lines_removed"] or 0,
            }
        )
    for group in groups.values():
        group["distros"] = sorted({member["distro_label"] for member in group["members"]})
    for row in conn.execute("SELECT patch_a, patch_b FROM patch_link"):
        a, b = group_of_patch.get(row["patch_a"]), group_of_patch.get(row["patch_b"])
        if a is None or b is None or a is b:
            continue
        for one, other in ((a, b), (b, a)):
            link = {"title": other["title"], "url": other["url"], "key": other["key"]}
            if link not in one["related"]:
                one["related"].append(link)
    return list(groups.values())


def summary(conn: sqlite3.Connection, groups: list[dict]) -> dict[str, int]:
    def count(sql: str) -> int:
        return conn.execute(sql).fetchone()[0]

    candidates = [group for group in groups if group["view"] == VIEW_CANDIDATE]
    return {
        "projects": count("SELECT COUNT(DISTINCT project_id) FROM package"),
        "packages": count("SELECT COUNT(*) FROM package WHERE collected_at IS NOT NULL"),
        "package_errors": count("SELECT COUNT(*) FROM package WHERE error IS NOT NULL"),
        "patches": count("SELECT COUNT(*) FROM patch"),
        "groups": len(groups),
        "candidates": len(candidates),
        "shared_candidates": sum(1 for group in candidates if group["n_families"] > 1),
        "already_upstream": sum(1 for group in groups if group["view"] == VIEW_UPSTREAM),
    }
