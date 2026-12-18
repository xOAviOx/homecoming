"""A thin wrapper around the git CLI. Git is both the transport and the diff engine."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from pathlib import Path


class GitError(RuntimeError):
    pass


def git(
    *args: str,
    cwd: Path | None = None,
    stdin: bytes | None = None,
    check: bool = True,
    timeout: float = 900,
) -> subprocess.CompletedProcess[bytes]:
    # Without GIT_TERMINAL_PROMPT=0 a missing repository makes git wait for a password forever.
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        proc = subprocess.run(
            ["git", *args], cwd=cwd, input=stdin, capture_output=True, env=env, timeout=timeout
        )
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git {args[0]} timed out after {timeout:.0f}s") from exc
    if check and proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise GitError(f"git {' '.join(args[:2])} failed: {detail[-1] if detail else 'no output'}")
    return proc


def output(*args: str, cwd: Path | None = None) -> str:
    return git(*args, cwd=cwd).stdout.decode("utf-8", "replace").strip()


def ls_remote(url: str, ref: str) -> str | None:
    """Return the commit a remote ref points at, without downloading anything."""
    out = output("ls-remote", url, ref)
    return out.split()[0] if out else None


def sync_shallow(
    url: str, dest: Path, ref: str = "HEAD", sparse: Sequence[str] | None = None
) -> str:
    """Make `dest` a depth-1 checkout of `ref` and return its commit id.

    With `sparse`, only those directories are checked out and only their file contents are
    downloaded. That is what makes a monorepo with 100,000 files cheap to read.
    """
    if (dest / ".git").exists():
        git("remote", "set-url", "origin", url, cwd=dest)
    else:
        dest.mkdir(parents=True, exist_ok=True)
        git("init", "-q", cwd=dest)
        git("remote", "add", "origin", url, cwd=dest)
    fetch = ["fetch", "-q", "--depth", "1"]
    if sparse is not None:
        git("sparse-checkout", "set", "--cone", *sparse, cwd=dest)
        fetch.append("--filter=blob:none")
    git(*fetch, "origin", ref, cwd=dest)
    git("checkout", "-q", "--force", "--detach", "FETCH_HEAD", cwd=dest)
    return output("rev-parse", "HEAD", cwd=dest)
