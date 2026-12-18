"""What every pipeline stage receives: settings, the database and a shared HTTP client."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cached_property

import httpx

from homecoming import db
from homecoming.config import ConfigError, ProjectSpec, Settings, load_projects


@dataclass
class Context:
    settings: Settings
    conn: sqlite3.Connection
    only: frozenset[str] = frozenset()
    log: Callable[[str], None] = print
    specs: dict[str, ProjectSpec] = field(default_factory=dict)

    @classmethod
    def open(
        cls,
        settings: Settings,
        only: Iterable[str] = (),
        log: Callable[[str], None] = print,
    ) -> Context:
        ctx = cls(settings, db.connect(settings.db_path), frozenset(only), log)
        try:
            ctx.sync_projects()
        except ConfigError:
            ctx.close()
            raise
        return ctx

    @cached_property
    def http(self) -> httpx.Client:
        return httpx.Client(
            headers={"User-Agent": self.settings.user_agent},
            timeout=60,
            follow_redirects=True,
        )

    def sync_projects(self) -> None:
        """Make the project table match projects.toml, which is the source of truth."""
        specs = load_projects(self.settings.projects_file)
        self.specs = {spec.name: spec for spec in specs}
        if unknown := sorted(self.only - self.specs.keys()):
            raise ConfigError(f"not in {self.settings.projects_file.name}: {', '.join(unknown)}")
        self.conn.executemany(
            "INSERT INTO project (name, upstream_repo, subdir) VALUES (?, ?, ?) "
            "ON CONFLICT (name) DO UPDATE SET "
            "upstream_repo = excluded.upstream_repo, subdir = excluded.subdir",
            [(spec.name, spec.upstream, spec.subdir) for spec in specs],
        )
        marks = ", ".join("?" * len(specs))
        self.conn.execute(f"DELETE FROM project WHERE name NOT IN ({marks})", list(self.specs))
        self.conn.commit()

    def projects(self) -> list[sqlite3.Row]:
        rows = self.conn.execute("SELECT * FROM project ORDER BY name").fetchall()
        return [row for row in rows if not self.only or row["name"] in self.only]

    def close(self) -> None:
        if "http" in self.__dict__:
            self.http.close()
        self.conn.close()
