from __future__ import annotations

from pathlib import Path

import pytest

from homecoming import gitutil
from homecoming.config import Settings
from homecoming.context import Context

UPSTREAM_FILES = {
    "src/a.c": (
        "int f(int x) {\n"
        "    if (x > 0)\n"
        "        return x;\n"
        "    return 0;\n"
        "}\n"
        "\n"
        "int g(void) {\n"
        "    return 2;\n"
        "}\n"
        "\n"
        "int h(void) {\n"
        "    return 3;\n"
        "}\n"
    ),
    "Makefile": "PREFIX = /usr/local\n",
}


def build_repo(
    path: Path,
    files: dict[str, str | None],
    branch: str = "main",
    symlinks: dict[str, str] | None = None,
) -> Path:
    """Create a git repository, or add a commit to one, without needing a git identity.

    The commit is written with `git fast-import`, which takes the author from its input.
    A value of None deletes the file.
    """
    parent = b""
    if (path / ".git").exists():
        parent = f"from refs/heads/{branch}^0\n".encode()
    else:
        path.mkdir(parents=True, exist_ok=True)
        gitutil.git("init", "-q", "-b", branch, cwd=path)
        # Let the fixture serve partial clones the way the real hosts do.
        gitutil.git("config", "uploadpack.allowFilter", "true", cwd=path)
        gitutil.git("config", "uploadpack.allowAnySHA1InWant", "true", cwd=path)
    stream = (
        f"commit refs/heads/{branch}\n".encode()
        + b"committer Fixture <fixture@example.invalid> 1700000000 +0000\n"
        + b"data 7\nfixture\n"
        + parent
    )
    for name, content in files.items():
        if content is None:
            stream += f"D {name}\n".encode()
            continue
        data = content.encode()
        stream += f"M 100644 inline {name}\ndata {len(data)}\n".encode() + data + b"\n"
    for name, target in (symlinks or {}).items():
        data = target.encode()
        stream += f"M 120000 inline {name}\ndata {len(data)}\n".encode() + data + b"\n"
    gitutil.git("fast-import", "--quiet", cwd=path, stdin=stream)
    gitutil.git("reset", "-q", "--hard", cwd=path)
    return path


@pytest.fixture
def make_repo():
    return build_repo


@pytest.fixture
def upstream(tmp_path: Path) -> Path:
    return build_repo(tmp_path / "upstream", UPSTREAM_FILES)


@pytest.fixture
def ctx(tmp_path: Path, upstream: Path):
    projects = tmp_path / "projects.toml"
    projects.write_text(
        f'[[project]]\nname = "demo"\nupstream = "{upstream.as_uri()}"\n', encoding="utf-8"
    )
    settings = Settings(
        db_path=tmp_path / "data" / "homecoming.sqlite",
        cache_dir=tmp_path / "cache",
        projects_file=projects,
    )
    context = Context.open(settings, log=lambda message: None)
    yield context
    context.close()
