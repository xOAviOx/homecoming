"""SQLite schema and connection. The database file is the pipeline's only state."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_VERSION = 1

# Shared tail for queries over one project's patches. Takes the project id as its parameter.
PROJECT_PATCHES = (
    "FROM patch JOIN package ON package.id = patch.package_id WHERE package.project_id = ?"
)

SCHEMA = """
CREATE TABLE project (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    upstream_repo TEXT NOT NULL,
    subdir TEXT NOT NULL DEFAULT '',
    upstream_head TEXT,
    verified_at TEXT
);

CREATE TABLE package (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    distro TEXT NOT NULL,
    name TEXT NOT NULL,
    version TEXT,
    revision TEXT,
    source_url TEXT,
    collected_at TEXT,
    error TEXT,
    UNIQUE (project_id, distro, name)
);

CREATE TABLE patch (
    id INTEGER PRIMARY KEY,
    package_id INTEGER NOT NULL REFERENCES package(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    position INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    raw BLOB NOT NULL,
    source_url TEXT,
    first_seen TEXT NOT NULL,
    -- written by normalize
    parser_version INTEGER NOT NULL DEFAULT 0,
    subject TEXT,
    author TEXT,
    forwarded TEXT,
    intent TEXT,
    build_only INTEGER,
    files TEXT,
    meta TEXT,
    n_blocks INTEGER,
    lines_added INTEGER,
    lines_removed INTEGER,
    -- written by verify
    upstream_status TEXT,
    checked_head TEXT,
    UNIQUE (package_id, filename)
);

CREATE TABLE fingerprint (
    patch_id INTEGER NOT NULL REFERENCES patch(id) ON DELETE CASCADE,
    fp TEXT NOT NULL,
    weight INTEGER NOT NULL,
    PRIMARY KEY (patch_id, fp)
) WITHOUT ROWID;

CREATE TABLE patch_group (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    representative_id INTEGER REFERENCES patch(id) ON DELETE SET NULL,
    title TEXT,
    n_patches INTEGER,
    n_distros INTEGER,
    n_families INTEGER,
    status TEXT,
    intent TEXT,
    score REAL,
    reasons TEXT,
    UNIQUE (project_id, key)
);

CREATE TABLE group_member (
    group_id INTEGER NOT NULL REFERENCES patch_group(id) ON DELETE CASCADE,
    patch_id INTEGER NOT NULL REFERENCES patch(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, patch_id)
) WITHOUT ROWID;

CREATE INDEX group_member_patch ON group_member(patch_id);

CREATE TABLE patch_link (
    patch_a INTEGER NOT NULL REFERENCES patch(id) ON DELETE CASCADE,
    patch_b INTEGER NOT NULL REFERENCES patch(id) ON DELETE CASCADE,
    similarity REAL NOT NULL,
    PRIMARY KEY (patch_a, patch_b)
) WITHOUT ROWID;

CREATE TABLE run (
    id INTEGER PRIMARY KEY,
    stage TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    stats TEXT NOT NULL
);
"""


class SchemaMismatch(RuntimeError):
    pass


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Pinned so that PRAGMA foreign_keys below runs outside a transaction, where it takes effect,
    # even if a future Python changes the default transaction mode.
    conn = sqlite3.connect(path, autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    elif version != SCHEMA_VERSION:
        conn.close()
        raise SchemaMismatch(
            f"{path} has schema version {version}, this code needs {SCHEMA_VERSION}. "
            "The database is rebuildable: delete it and rerun `homecoming run`."
        )
    return conn


def utcnow() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_run(conn: sqlite3.Connection, stage: str, started_at: str, stats: dict) -> None:
    conn.execute(
        "INSERT INTO run (stage, started_at, finished_at, stats) VALUES (?, ?, ?, ?)",
        (stage, started_at, utcnow(), json.dumps(stats, sort_keys=True)),
    )
    conn.commit()
