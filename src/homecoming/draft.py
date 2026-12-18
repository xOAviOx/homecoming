"""Prepare a contribution for a person to review and submit.

This module writes files and nothing else. Homecoming must never open a pull request, send
mail or push a branch on its own: see AGENTS.md, "Rules that never bend".
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from homecoming import report
from homecoming.patchparse import parse_patch

_EMAIL_AUTHOR_RE = re.compile(r"^[^<>]+<[^<>@\s]+@[^<>\s]+>$")


class DraftError(LookupError):
    pass


def write_draft(conn: sqlite3.Connection, project: str, key: str, out: Path) -> Path:
    matches = [
        group
        for group in report.load_groups(conn, {project})
        if group["key"].startswith(key.lower())
    ]
    if not matches:
        raise DraftError(f"no group {key!r} in project {project!r}")
    if len(matches) > 1:
        raise DraftError(f"{key!r} matches {len(matches)} groups in {project!r}; give more of it")
    group = matches[0]
    row = conn.execute(
        "SELECT raw, filename FROM patch WHERE id = ?", (group["representative_id"],)
    ).fetchone()
    raw = bytes(row["raw"])

    target = out / f"{group['project']}-{group['key']}"
    target.mkdir(parents=True, exist_ok=True)
    (target / "change.patch").write_bytes(raw)
    description = parse_patch(raw, row["filename"]).header
    (target / "PR.md").write_text(render(group, description), encoding="utf-8")
    return target


def render(group: dict, description: str) -> str:
    authors = list(dict.fromkeys(m["author"] for m in group["members"] if m["author"]))
    lines = [
        f"# {group['title']}",
        "",
        "<!-- Prepared by Homecoming. This is a starting point, not a finished contribution.",
        "     Rewrite it in your own words after you have read and tested the patch. -->",
        "",
        "## What this changes",
        "",
        "TODO: describe the bug and the fix in your own words.",
        "",
    ]
    if description:
        lines += [
            "The description shipped with the patch:",
            "",
            *[f"> {line}".rstrip() for line in description.splitlines()],
            "",
        ]
    lines += [
        "## Where it comes from",
        "",
        f"{group['n_distros']} "
        f"{'distribution carries' if group['n_distros'] == 1 else 'distributions carry'} "
        "this change as a patch on top of the released source:",
        "",
    ]
    for member in group["members"]:
        author = f", by {member['author']}" if member["author"] else ""
        lines.append(
            f"- {member['distro_label']} `{member['package']}` {member['version']}: "
            f"[{member['filename']}]({member['source_url']}){author}"
        )
    head = group["upstream_head"][:12] or "an unknown commit"
    lines += [
        "",
        f"Checked against {group['upstream_repo']} at `{head}`: "
        f"{report.STATUS_LABELS[group['status']].lower()}.",
        "",
        "## Credit",
        "",
    ]
    if authors:
        lines += ["The patch was written by:", "", *[f"- {author}" for author in authors], ""]
        trailers = [f"Co-authored-by: {a}" for a in authors if _EMAIL_AUTHOR_RE.match(a)]
        if trailers:
            lines += ["Keep their names on the commit:", "", "```", *trailers, "```", ""]
    else:
        lines += [
            "The patch files do not name an author. Look at the distribution's history for",
            "the file (links above) and credit whoever added it.",
            "",
        ]
    lines += [
        "## Before you submit",
        "",
        "- [ ] I read the whole patch and understand what it does.",
        "- [ ] The bug still exists in upstream's latest code, and I can describe how to hit it.",
        "- [ ] Upstream has no open or rejected issue or pull request for the same change.",
        "- [ ] `git apply change.patch` works on a fresh checkout and the project's tests pass.",
        "- [ ] I followed upstream's contribution guide (sign-off, tests, changelog, AI policy).",
        "- [ ] The original authors are credited in the commit and in the description.",
        "",
    ]
    return "\n".join(lines)
