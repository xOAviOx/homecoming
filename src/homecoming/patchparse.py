"""Turn a raw patch file into metadata and change-block fingerprints.

Pure functions only: no I/O and no git. See docs/ARCHITECTURE.md, "Fingerprints".
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from email.errors import HeaderParseError
from email.header import decode_header, make_header
from pathlib import PurePosixPath

# Bump when parsing or fingerprinting changes, so `normalize` reprocesses stored patches.
PARSER_VERSION = 1

_HUNK_RE = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
_GIT_FROM_RE = re.compile(r"^From ([0-9a-f]{40}) ")
_FIELD_RE = re.compile(r"^([A-Za-z][A-Za-z0-9-]*):[ \t]*(.*)$")
_TIMESTAMP_RE = re.compile(r"\s+\d{4}-\d\d-\d\d[ T]\d\d:\d\d.*$")
_SUBJECT_PREFIX_RE = re.compile(r"^(?:\[[^\]]*\]\s*)+")
_BACKPORT_RE = re.compile(
    r"cherry[- ]picked from|backport(?:ed)? (?:of|from)|upstream commit", re.IGNORECASE
)
_DISTRO_NAME_RE = re.compile(
    r"(?:^|[-_.])(?:debian|ubuntu|fedora|redhat|rhel|gentoo|alpine|distro|vendor)(?:[-_.]|$)"
)

_KNOWN_FIELDS = frozenset(
    {
        "description",
        "subject",
        "author",
        "from",
        "origin",
        "bug",
        "forwarded",
        "applied-upstream",
        "last-update",
        "date",
        "upstream-status",
    }
)
_BUILD_NAMES = frozenset(
    {
        "configure",
        "configure.ac",
        "configure.in",
        "makefile",
        "makefile.am",
        "makefile.in",
        "gnumakefile",
        "cmakelists.txt",
        "meson.build",
        "meson_options.txt",
        "meson.options",
        "setup.py",
        "setup.cfg",
        "pyproject.toml",
        "aclocal.m4",
        "config.sub",
        "config.guess",
        "ltmain.sh",
        "autogen.sh",
        "sconstruct",
        "cargo.toml",
    }
)
_BUILD_SUFFIXES = (".cmake", ".cmake.in", ".m4", ".mk", ".am", ".ac", ".pc.in", ".pro", ".pri")


@dataclass
class ParsedPatch:
    files: list[str] = field(default_factory=list)
    fingerprints: dict[str, int] = field(default_factory=dict)
    n_blocks: int = 0
    lines_added: int = 0
    lines_removed: int = 0
    meta: dict[str, str] = field(default_factory=dict)
    subject: str = ""
    author: str = ""
    forwarded: str = "unknown"
    intent: str = "unknown"
    build_only: bool = False
    # Everything before the first diff: the description a person wrote.
    header: str = ""


def parse_patch(raw: bytes, filename: str = "") -> ParsedPatch:
    # split("\n"), not splitlines(): C sources contain form feeds, which splitlines() breaks on.
    text = raw.decode("utf-8", errors="replace")
    lines = [line.removesuffix("\r") for line in text.split("\n")]
    parsed = ParsedPatch()
    header_end = len(lines)
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            header_end = min(header_end, i)
            path = _display_path(_clean_path(line[4:]), _clean_path(lines[i + 1][4:]))
            i = _parse_hunks(lines, i + 2, path, parsed)
        else:
            if line.startswith(("diff ", "Index: ")):
                header_end = min(header_end, i)
            i += 1

    header = lines[:header_end]
    parsed.header = "\n".join(header).strip()
    parsed.meta = _parse_header(header)
    subject = _decode(parsed.meta.get("subject") or parsed.meta.get("description") or "")
    parsed.subject = _SUBJECT_PREFIX_RE.sub("", subject).strip() or _subject_from(filename)
    parsed.author = _decode(parsed.meta.get("author") or parsed.meta.get("from") or "")
    parsed.forwarded = _forwarded(parsed.meta)
    parsed.intent = _intent(parsed, parsed.header, filename)
    parsed.build_only = bool(parsed.files) and all(_is_build_file(f) for f in parsed.files)
    return parsed


def _parse_hunks(lines: list[str], i: int, path: str, parsed: ParsedPatch) -> int:
    found = False
    while i < len(lines) and (match := _HUNK_RE.match(lines[i])):
        found = True
        old_left = int(match.group(1) or 1)
        new_left = int(match.group(2) or 1)
        i += 1
        removed: list[str] = []
        added: list[str] = []
        # Counting lines against the hunk header is what keeps a removed "-- x" line
        # (rendered as "--- x") from being mistaken for the next file header.
        while i < len(lines) and (old_left > 0 or new_left > 0):
            line = lines[i]
            if line.startswith("-"):
                removed.append(line[1:])
                old_left -= 1
            elif line.startswith("+"):
                added.append(line[1:])
                new_left -= 1
            elif line.startswith("\\"):
                pass
            elif line.startswith(" ") or not line:
                _add_block(parsed, path, removed, added)
                removed, added = [], []
                old_left -= 1
                new_left -= 1
            else:
                break
            i += 1
        _add_block(parsed, path, removed, added)
        if i < len(lines) and lines[i].startswith("\\"):
            i += 1
    if found and path not in parsed.files:
        parsed.files.append(path)
    return i


def _add_block(parsed: ParsedPatch, path: str, removed: list[str], added: list[str]) -> None:
    """Fingerprint one change block: a run of removed/added lines between context lines."""
    if not removed and not added:
        return
    parsed.lines_removed += len(removed)
    parsed.lines_added += len(added)
    removed_norm = [norm for line in removed if (norm := " ".join(line.split()))]
    added_norm = [norm for line in added if (norm := " ".join(line.split()))]
    # A block of only braces or blank lines says nothing about which change this is.
    if not any(ch.isalnum() for line in (*removed_norm, *added_norm) for ch in line):
        return
    digest = hashlib.sha1(usedforsecurity=False)
    digest.update(PurePosixPath(path).name.encode())
    for line in removed_norm:
        digest.update(b"\n-" + line.encode())
    for line in added_norm:
        digest.update(b"\n+" + line.encode())
    fp = digest.hexdigest()[:16]
    parsed.fingerprints[fp] = parsed.fingerprints.get(fp, 0) + len(removed_norm) + len(added_norm)
    parsed.n_blocks += 1


def _clean_path(text: str) -> str:
    path = _TIMESTAMP_RE.sub("", text.split("\t", 1)[0]).strip()
    if len(path) >= 2 and path[0] == path[-1] == '"':
        path = path[1:-1]
    return path


def _display_path(old: str, new: str) -> str:
    """Best guess at the path inside the source tree, without the a/ b/ or pkg-1.0/ prefix."""
    path, other = (old, new) if new == "/dev/null" else (new, old)
    if path.startswith(("a/", "b/")) and (other == "/dev/null" or other.startswith(("a/", "b/"))):
        return path[2:]
    head, sep, rest = path.partition("/")
    if sep and other != "/dev/null" and other.partition("/")[0] != head:
        return rest
    return path


def _parse_header(header: list[str]) -> dict[str, str]:
    meta: dict[str, str] = {}
    for line in header:
        if line.strip():
            if match := _GIT_FROM_RE.match(line):
                meta["git-sha"] = match.group(1)
            break
    current = ""
    for line in header:
        if current and line[:1] in (" ", "\t") and line.strip():
            # A folded mail Subject continues on the next line. A DEP-3 Description's
            # following lines are the long text, which is not part of the title.
            if current == "subject":
                meta[current] += " " + line.strip()
            continue
        current = ""
        match = _FIELD_RE.match(line)
        if not match:
            continue
        key = match.group(1).lower()
        if (key in _KNOWN_FIELDS or key.startswith("bug-")) and key not in meta:
            meta[key] = match.group(2).strip()
            current = key
    return meta


def _decode(value: str) -> str:
    if "=?" not in value:
        return value
    try:
        return str(make_header(decode_header(value)))
    except (HeaderParseError, UnicodeDecodeError, LookupError):
        return value


def _subject_from(filename: str) -> str:
    stem = PurePosixPath(filename).name
    for suffix in (".patch", ".diff"):
        stem = stem.removesuffix(suffix)
    stem = re.sub(r"^\d+[-_]", "", stem)
    return re.sub(r"[-_]+", " ", stem).strip()


def _forwarded(meta: dict[str, str]) -> str:
    value = meta.get("forwarded", "").strip().lower()
    if value == "no":
        return "no"
    if value.startswith(("not-needed", "not needed")):
        return "not-needed"
    if value:
        return "yes"
    status = meta.get("upstream-status", "").lower()
    if status.startswith(("inappropriate", "denied")):
        return "not-needed"
    if status.startswith(("submitted", "accepted", "backport")):
        return "yes"
    if status.startswith("pending"):
        return "no"
    # DEP-3: a missing Forwarded field means "yes" when an upstream Bug is given.
    return "yes" if "bug" in meta else "unknown"


def _intent(parsed: ParsedPatch, header_text: str, filename: str) -> str:
    meta = parsed.meta
    if (
        meta.get("origin", "").lower().startswith(("upstream", "backport"))
        or "applied-upstream" in meta
        or meta.get("upstream-status", "").lower().startswith("backport")
        or _BACKPORT_RE.search(header_text)
    ):
        return "backport"
    if parsed.forwarded == "not-needed":
        return "distro-specific"
    if parsed.files and all(f.startswith("debian/") for f in parsed.files):
        return "distro-specific"
    if _DISTRO_NAME_RE.search(PurePosixPath(filename).name.lower()):
        return "distro-specific"
    return "unknown"


def _is_build_file(path: str) -> bool:
    name = PurePosixPath(path).name.lower()
    return name in _BUILD_NAMES or name.endswith(_BUILD_SUFFIXES)
