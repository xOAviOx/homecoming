"""Settings and the curated seed list (projects.toml)."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from homecoming import __version__

# A project name becomes a directory name and a URL path.
_NAME_RE = re.compile(r"[a-z0-9][a-z0-9+._-]*")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ProjectSpec:
    name: str
    upstream: str
    subdir: str = ""
    packages: dict[str, tuple[str, ...]] = field(default_factory=dict)
    exclude: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Settings:
    db_path: Path
    cache_dir: Path
    projects_file: Path
    contact_url: str = ""

    @classmethod
    def from_env(cls, root: Path | None = None) -> Settings:
        root = root or Path.cwd()
        env = os.environ
        return cls(
            db_path=Path(env.get("HOMECOMING_DB") or root / "data" / "homecoming.sqlite"),
            cache_dir=Path(env.get("HOMECOMING_CACHE") or root / ".cache"),
            projects_file=Path(env.get("HOMECOMING_PROJECTS") or root / "projects.toml"),
            contact_url=env.get("HOMECOMING_CONTACT_URL", ""),
        )

    @property
    def user_agent(self) -> str:
        detail = f"+{self.contact_url}" if self.contact_url else "prototype, not yet published"
        return f"homecoming/{__version__} ({detail})"


def load_projects(path: Path) -> list[ProjectSpec]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"projects file not found: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc

    specs: list[ProjectSpec] = []
    seen: set[str] = set()
    for number, raw in enumerate(data.get("project", []), start=1):
        name, upstream = raw.get("name"), raw.get("upstream")
        if not name or not upstream:
            raise ConfigError(f"{path}: project #{number} needs both 'name' and 'upstream'")
        if not _NAME_RE.fullmatch(str(name)):
            raise ConfigError(f"{path}: project name {name!r} has characters we do not allow")
        if name in seen:
            raise ConfigError(f"{path}: project '{name}' is listed twice")
        seen.add(name)
        specs.append(
            ProjectSpec(
                name=name,
                upstream=upstream,
                subdir=str(raw.get("subdir", "")).strip("/"),
                packages=_names(raw.get("packages", {}), f"{path}: {name}.packages"),
                exclude=_names(raw.get("exclude", {}), f"{path}: {name}.exclude"),
            )
        )
    if not specs:
        raise ConfigError(f"{path}: no [[project]] entries")
    return specs


def _names(table: object, where: str) -> dict[str, tuple[str, ...]]:
    if not isinstance(table, dict) or not all(isinstance(v, list) for v in table.values()):
        raise ConfigError(f"{where} must map a distro to a list of package names")
    return {distro: tuple(names) for distro, names in table.items()}
