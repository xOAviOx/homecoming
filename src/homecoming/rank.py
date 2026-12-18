"""Stage 6: describe and score each group. See docs/ARCHITECTURE.md, "Ranking"."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING

from homecoming.distros import DISTROS
from homecoming.verify import IN_UPSTREAM, NEEDS_REVIEW, NO_DIFF, NOT_IN_UPSTREAM, UNCHECKED

if TYPE_CHECKING:
    from homecoming.context import Context

# If any member is already upstream the change is upstream: the other copies only fail to
# apply because they were written against an older release.
_STATUS_ORDER = (IN_UPSTREAM, NOT_IN_UPSTREAM, NEEDS_REVIEW, UNCHECKED, NO_DIFF)
_CVE_RE = re.compile(r"CVE-\d{4}-\d+", re.IGNORECASE)

CANDIDATE = "candidate"
POINTS_PER_EXTRA_FAMILY = 30
POINTS_APPLIES = 25
POINTS_BUG = 10
POINTS_NOT_FORWARDED = 5
POINTS_MAX_AGE = 10
PENALTY_NOT_A_FIX = 40


@dataclass(frozen=True)
class Member:
    patch_id: int
    distro: str
    status: str
    intent: str
    build_only: bool
    forwarded: str
    subject: str
    author: str
    filename: str
    meta: dict[str, str]


@dataclass(frozen=True)
class Ranked:
    representative_id: int
    title: str
    n_patches: int
    n_distros: int
    n_families: int
    status: str
    intent: str
    score: int
    reasons: list[str]


def rank_group(members: Sequence[Member], today: date) -> Ranked:
    distros = {member.distro for member in members}
    families = {DISTROS[d].family if d in DISTROS else d for d in distros}
    statuses = {member.status for member in members}
    status = next(s for s in _STATUS_ORDER if s in statuses)
    intent = _intent(members)
    representative = min(members, key=lambda m: (m.status != status, not m.author, m.patch_id))

    score = 0
    reasons: list[str] = []

    def add(points: int, reason: str) -> None:
        nonlocal score
        score += points
        reasons.append(f"{reason} ({points:+d})")

    if status == IN_UPSTREAM:
        reasons.append("upstream already contains this change; distros can drop the patch")
    elif status == NO_DIFF:
        reasons.append("the file has no diff we can read")
    else:
        if len(families) > 1:
            add(
                POINTS_PER_EXTRA_FAMILY * (len(families) - 1),
                f"{len(families)} unrelated distributions made this change",
            )
        if status == NOT_IN_UPSTREAM:
            add(POINTS_APPLIES, "applies cleanly to upstream's latest code")
        if any(_has_bug_link(member) for member in members):
            add(POINTS_BUG, "links a bug report or CVE")
        if any(member.forwarded == "no" for member in members):
            add(POINTS_NOT_FORWARDED, "marked as never sent upstream")
        dates = [d for member in members if (d := _patch_date(member.meta))]
        if dates and (years := (today - min(dates)).days / 365.25) >= 0.5:
            add(min(POINTS_MAX_AGE, int(years * 2)), f"carried since {min(dates).year}")
        if intent == "backport":
            add(-PENALTY_NOT_A_FIX, "marked as taken from upstream")
        elif intent != CANDIDATE:
            add(-PENALTY_NOT_A_FIX, "looks specific to a distro or its build setup")

    return Ranked(
        representative_id=representative.patch_id,
        title=representative.subject or representative.filename,
        n_patches=len(members),
        n_distros=len(distros),
        n_families=len(families),
        status=status,
        intent=intent,
        score=max(score, 0),
        reasons=reasons,
    )


def _intent(members: Sequence[Member]) -> str:
    if any(member.intent == "backport" for member in members):
        return "backport"
    if all(member.intent == "distro-specific" for member in members):
        return "distro-specific"
    if all(member.build_only for member in members):
        return "build"
    return CANDIDATE


def _has_bug_link(member: Member) -> bool:
    if any(key == "bug" or key.startswith("bug-") for key in member.meta):
        return True
    return bool(_CVE_RE.search(f"{member.subject} {member.filename}"))


def _patch_date(meta: dict[str, str]) -> date | None:
    for key in ("last-update", "date"):
        value = meta.get(key, "").strip()
        if not value:
            continue
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            pass
        try:
            return parsedate_to_datetime(value).date()
        except (TypeError, ValueError):
            pass
    return None


def run(ctx: Context) -> dict[str, int]:
    conn = ctx.conn
    today = datetime.now(UTC).date()
    stats = {"groups_ranked": 0, "candidates_in_2plus_families": 0}
    for project in ctx.projects():
        groups: dict[int, list[Member]] = defaultdict(list)
        for row in conn.execute(
            "SELECT group_member.group_id, patch.id, package.distro, patch.upstream_status, "
            "patch.intent, patch.build_only, patch.forwarded, patch.subject, patch.author, "
            "patch.filename, patch.meta FROM group_member "
            "JOIN patch ON patch.id = group_member.patch_id "
            "JOIN package ON package.id = patch.package_id "
            "WHERE package.project_id = ? ORDER BY patch.id",
            (project["id"],),
        ):
            groups[row["group_id"]].append(
                Member(
                    patch_id=row["id"],
                    distro=row["distro"],
                    status=row["upstream_status"] or UNCHECKED,
                    intent=row["intent"] or "unknown",
                    build_only=bool(row["build_only"]),
                    forwarded=row["forwarded"] or "unknown",
                    subject=row["subject"] or "",
                    author=row["author"] or "",
                    filename=row["filename"],
                    meta=json.loads(row["meta"] or "{}"),
                )
            )
        for group_id, members in groups.items():
            ranked = rank_group(members, today)
            conn.execute(
                "UPDATE patch_group SET representative_id = ?, title = ?, n_patches = ?, "
                "n_distros = ?, n_families = ?, status = ?, intent = ?, score = ?, reasons = ? "
                "WHERE id = ?",
                (
                    ranked.representative_id,
                    ranked.title,
                    ranked.n_patches,
                    ranked.n_distros,
                    ranked.n_families,
                    ranked.status,
                    ranked.intent,
                    ranked.score,
                    json.dumps(ranked.reasons),
                    group_id,
                ),
            )
            stats["groups_ranked"] += 1
            if is_open_candidate(ranked.intent, ranked.status) and ranked.n_families > 1:
                stats["candidates_in_2plus_families"] += 1
        conn.commit()
    return stats


def is_open_candidate(intent: str, status: str) -> bool:
    """True for a group worth a maintainer's time: a likely fix that upstream lacks."""
    return intent == CANDIDATE and status in (NOT_IN_UPSTREAM, NEEDS_REVIEW, UNCHECKED)
