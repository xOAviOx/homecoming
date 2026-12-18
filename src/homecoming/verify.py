"""Stage 5: test every patch against the upstream project's latest code.

See docs/ARCHITECTURE.md, "Verification".
"""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from homecoming import db, gitutil

if TYPE_CHECKING:
    from homecoming.context import Context

IN_UPSTREAM = "in-upstream"
NOT_IN_UPSTREAM = "not-in-upstream"
NEEDS_REVIEW = "needs-review"
NO_DIFF = "no-diff"
UNCHECKED = "unchecked"

# Distros disagree on how many leading path components a patch carries.
_STRIP_LEVELS = (1, 0, 2)
_WORKERS = 8


def check_patch(repo: Path, raw: bytes, subdir: str = "") -> str:
    """Say whether the checked-out tree at `repo` already contains the change in `raw`."""
    for strip in _STRIP_LEVELS:
        forward = _applies(repo, raw, strip, subdir, reverse=False)
        backward = _applies(repo, raw, strip, subdir, reverse=True)
        if forward and backward:
            return NEEDS_REVIEW
        if forward:
            return NOT_IN_UPSTREAM
        if backward:
            return IN_UPSTREAM
    return NEEDS_REVIEW


def _applies(repo: Path, raw: bytes, strip: int, subdir: str, reverse: bool) -> bool:
    args = ["apply", "--check", f"-p{strip}"]
    if reverse:
        args.append("--reverse")
    if subdir:
        args.append(f"--directory={subdir}")
    try:
        return gitutil.git(*args, "-", cwd=repo, stdin=raw, check=False, timeout=60).returncode == 0
    except gitutil.GitError:
        return False


def run(ctx: Context) -> dict[str, int]:
    conn = ctx.conn
    stats: Counter[str] = Counter()
    for project in ctx.projects():
        name, project_id = project["name"], project["id"]
        total = conn.execute(f"SELECT COUNT(*) {db.PROJECT_PATCHES}", (project_id,)).fetchone()[0]
        if not total:
            continue
        repo = ctx.settings.cache_dir / "upstream" / name
        try:
            head = gitutil.sync_shallow(project["upstream_repo"], repo)
        except gitutil.GitError as exc:
            ctx.log(f"verify {name}: upstream is unavailable: {exc}")
            stats["upstream_unavailable"] += 1
            continue
        rows = conn.execute(
            f"SELECT patch.id, patch.raw, patch.files {db.PROJECT_PATCHES} "
            "AND patch.parser_version > 0 AND patch.checked_head IS NOT ?",
            (project_id, head),
        ).fetchall()

        def check(row, repo=repo, subdir=project["subdir"]) -> str:
            if row["files"] in (None, "[]"):
                return NO_DIFF
            return check_patch(repo, row["raw"], subdir)

        with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
            statuses = list(pool.map(check, rows))
        conn.executemany(
            "UPDATE patch SET upstream_status = ?, checked_head = ? WHERE id = ?",
            [(status, head, row["id"]) for status, row in zip(statuses, rows, strict=True)],
        )
        conn.execute(
            "UPDATE project SET upstream_head = ?, verified_at = ? WHERE id = ?",
            (head, db.utcnow(), project_id),
        )
        conn.commit()
        stats.update(statuses)
        stats["patches_checked"] += len(rows)
        ctx.log(f"verify {name}: {len(rows)} of {total} patches checked at {head[:12]}")
    return dict(stats)
