"""Stage 7: write the static site and data.json from the database."""

from __future__ import annotations

import json
import shutil
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING

from jinja2 import Environment, PackageLoader, select_autoescape

from homecoming import db, report

if TYPE_CHECKING:
    from homecoming.context import Context

# A page that shows a megabyte of diff helps nobody; the link to the source remains.
MAX_DIFF_CHARS = 150_000
_STATIC = ("style.css", "app.js")


def run(ctx: Context, out: Path) -> dict[str, int]:
    conn = ctx.conn
    env = Environment(
        loader=PackageLoader("homecoming"),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    groups = report.load_groups(conn)
    shared = {
        "generated_at": db.utcnow(),
        "status_labels": report.STATUS_LABELS,
        "intent_labels": report.INTENT_LABELS,
    }

    # Group pages are rebuilt from scratch so pages of vanished groups do not linger.
    shutil.rmtree(out / "g", ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    for name in _STATIC:
        source = resources.files("homecoming") / "templates" / name
        (out / name).write_bytes(source.read_bytes())

    index = env.get_template("index.html").render(
        root="",
        groups=groups,
        projects=sorted({group["project"] for group in groups}),
        summary=report.summary(conn, groups),
        **shared,
    )
    (out / "index.html").write_text(index, encoding="utf-8")

    page = env.get_template("group.html")
    for group in groups:
        raw = conn.execute(
            "SELECT raw FROM patch WHERE id = ?", (group["representative_id"],)
        ).fetchone()
        diff = bytes(raw["raw"]).decode("utf-8", "replace") if raw else ""
        path = out / group["url"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            page.render(
                root="../../",
                group=group,
                diff=diff[:MAX_DIFF_CHARS],
                diff_cut=len(diff) > MAX_DIFF_CHARS,
                **shared,
            ),
            encoding="utf-8",
        )

    data = {
        "generated_at": shared["generated_at"],
        "summary": report.summary(conn, groups),
        "groups": [
            {key: value for key, value in group.items() if key != "representative_id"}
            for group in groups
        ],
    }
    (out / "data.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    return {"groups_published": len(groups)}
