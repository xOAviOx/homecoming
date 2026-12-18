"""Group equivalent patches within one project. See docs/ARCHITECTURE.md, "Grouping"."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations
from typing import TYPE_CHECKING

from homecoming.db import PROJECT_PATCHES

if TYPE_CHECKING:
    from homecoming.context import Context

GROUP_THRESHOLD = 0.8
CONTAIN_THRESHOLD = 0.9

Signature = Mapping[str, int]


@dataclass(frozen=True)
class Link:
    a: int
    b: int
    similarity: float


def similarity(a: Signature, b: Signature) -> tuple[float, float]:
    """Return (weighted Jaccard, share of the smaller patch that the larger one contains)."""
    shared = sum(min(a[fp], b[fp]) for fp in a.keys() & b.keys())
    total_a, total_b = sum(a.values()), sum(b.values())
    union = total_a + total_b - shared
    smaller = min(total_a, total_b)
    return (shared / union if union else 0.0, shared / smaller if smaller else 0.0)


def group_patches(
    signatures: Mapping[int, Signature],
    *,
    threshold: float = GROUP_THRESHOLD,
    containment: float = CONTAIN_THRESHOLD,
) -> tuple[list[list[int]], list[Link]]:
    """Return groups of equivalent patches, plus links where one patch contains another."""
    parent = {patch_id: patch_id for patch_id in signatures}

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    by_fingerprint: dict[str, list[int]] = defaultdict(list)
    for patch_id, signature in signatures.items():
        for fp in signature:
            by_fingerprint[fp].append(patch_id)
    pairs = {pair for ids in by_fingerprint.values() for pair in combinations(sorted(ids), 2)}

    candidates: list[Link] = []
    for a, b in sorted(pairs):
        jaccard, contained = similarity(signatures[a], signatures[b])
        if jaccard >= threshold:
            root_a, root_b = find(a), find(b)
            if root_a != root_b:
                parent[max(root_a, root_b)] = min(root_a, root_b)
        elif contained >= containment:
            candidates.append(Link(a, b, contained))

    groups: dict[int, list[int]] = defaultdict(list)
    for patch_id in sorted(signatures):
        groups[find(patch_id)].append(patch_id)
    links = [link for link in candidates if find(link.a) != find(link.b)]
    return sorted(groups.values()), links


def run(ctx: Context) -> dict[str, int]:
    conn = ctx.conn
    stats: Counter[str] = Counter()
    for project in ctx.projects():
        project_id = project["id"]
        patches = conn.execute(
            f"SELECT patch.id, patch.sha256 {PROJECT_PATCHES}", (project_id,)
        ).fetchall()
        sha = {row["id"]: row["sha256"] for row in patches}
        signatures: dict[int, dict[str, int]] = {patch_id: {} for patch_id in sha}
        for row in conn.execute(
            "SELECT fingerprint.patch_id, fingerprint.fp, fingerprint.weight FROM fingerprint "
            "JOIN patch ON patch.id = fingerprint.patch_id "
            "JOIN package ON package.id = patch.package_id WHERE package.project_id = ?",
            (project_id,),
        ):
            signatures[row["patch_id"]][row["fp"]] = row["weight"]
        # Files we could not parse still group when they are byte-identical. This also keeps
        # group keys unique, because a key is the smallest sha256 among the members.
        for patch_id, signature in signatures.items():
            if not signature:
                signature[f"sha256:{sha[patch_id]}"] = 1

        groups, links = group_patches(signatures)

        conn.execute("DELETE FROM patch_group WHERE project_id = ?", (project_id,))
        conn.execute(
            f"DELETE FROM patch_link WHERE patch_a IN (SELECT patch.id {PROJECT_PATCHES})",
            (project_id,),
        )
        for members in groups:
            key = min(sha[member] for member in members)[:12]
            cursor = conn.execute(
                "INSERT INTO patch_group (project_id, key) VALUES (?, ?)", (project_id, key)
            )
            conn.executemany(
                "INSERT INTO group_member (group_id, patch_id) VALUES (?, ?)",
                [(cursor.lastrowid, member) for member in members],
            )
        conn.executemany(
            "INSERT INTO patch_link (patch_a, patch_b, similarity) VALUES (?, ?, ?)",
            [(link.a, link.b, link.similarity) for link in links],
        )
        conn.commit()
        stats["groups"] += len(groups)
        stats["groups_with_2plus_patches"] += sum(1 for members in groups if len(members) > 1)
        stats["contains_links"] += len(links)
    return dict(stats)
