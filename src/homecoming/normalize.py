"""Stage 3: parse stored patches into metadata and fingerprints."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from homecoming.patchparse import PARSER_VERSION, parse_patch

if TYPE_CHECKING:
    from homecoming.context import Context


def run(ctx: Context) -> dict[str, int]:
    conn = ctx.conn
    rows = conn.execute(
        "SELECT id, filename, raw FROM patch WHERE parser_version != ?", (PARSER_VERSION,)
    ).fetchall()
    without_diff = 0
    for row in rows:
        parsed = parse_patch(row["raw"], row["filename"])
        without_diff += not parsed.files
        conn.execute(
            "UPDATE patch SET parser_version = ?, subject = ?, author = ?, forwarded = ?, "
            "intent = ?, build_only = ?, files = ?, meta = ?, n_blocks = ?, lines_added = ?, "
            "lines_removed = ?, upstream_status = NULL, checked_head = NULL WHERE id = ?",
            (
                PARSER_VERSION,
                parsed.subject,
                parsed.author,
                parsed.forwarded,
                parsed.intent,
                int(parsed.build_only),
                json.dumps(parsed.files),
                json.dumps(parsed.meta, sort_keys=True),
                parsed.n_blocks,
                parsed.lines_added,
                parsed.lines_removed,
                row["id"],
            ),
        )
        conn.execute("DELETE FROM fingerprint WHERE patch_id = ?", (row["id"],))
        conn.executemany(
            "INSERT INTO fingerprint (patch_id, fp, weight) VALUES (?, ?, ?)",
            [(row["id"], fp, weight) for fp, weight in parsed.fingerprints.items()],
        )
    conn.commit()
    return {"patches_parsed": len(rows), "patches_without_a_diff": without_diff}
