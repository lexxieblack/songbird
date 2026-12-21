"""Packaged user-facing release notes and their Markdown parser."""

import re
from datetime import date
from importlib.resources import files

from pydantic import BaseModel, ConfigDict

from songbird.utils.text import split_paragraph_to_sentences

_HEADING = re.compile(r"^## (\d+\.\d+\.\d+) — (\d{4}-\d{2}-\d{2})$")
_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_CHANGELOG_PACKAGE = "songbird.data"
_CHANGELOG_FILE = "changelog.md"
PAGE_CHAR_LIMIT = 3500


class ChangelogEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: str
    released: date
    body: str


class ChangelogParseError(ValueError):
    """The packaged changelog is malformed."""


def _version_key(version: str) -> tuple[int, int, int]:
    match = _SEMVER.fullmatch(version)
    if match is None:
        raise ChangelogParseError(f"invalid semantic version {version!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def parse_changelog(text: str) -> tuple[ChangelogEntry, ...]:
    """Parse a Markdown changelog whose level-2 headings are versions, newest first."""
    entries: list[ChangelogEntry] = []
    version: str | None = None
    released: date | None = None
    body_lines: list[str] = []
    previous_key: tuple[int, int, int] | None = None
    seen: set[str] = set()

    def finish_entry(line_number: int) -> None:
        nonlocal version, released, body_lines
        if version is None or released is None:
            return
        body = "\n".join(body_lines).strip()
        if not body:
            raise ChangelogParseError(f"line {line_number}: version {version} has no notes")
        entries.append(ChangelogEntry(version=version, released=released, body=body))
        body_lines = []

    for line_number, line in enumerate(text.splitlines(), start=1):
        if line.startswith("## "):
            match = _HEADING.fullmatch(line)
            if match is None:
                raise ChangelogParseError(f"line {line_number}: expected a heading like '## 4.0.0 — 2026-12-18', got {line!r}")
            finish_entry(line_number)
            if version is not None:
                previous_key = _version_key(version)
            candidate, released_text = match.groups()
            if candidate in seen:
                raise ChangelogParseError(f"line {line_number}: duplicate version {candidate}")
            key = _version_key(candidate)
            if previous_key is not None and key >= previous_key:
                raise ChangelogParseError(f"line {line_number}: versions must be newest first")
            try:
                released = date.fromisoformat(released_text)
            except ValueError as error:
                raise ChangelogParseError(f"line {line_number}: invalid release date {released_text!r}") from error
            version = candidate
            seen.add(candidate)
            continue
        if version is None:
            if line.strip():
                raise ChangelogParseError(f"line {line_number}: notes must start with a version heading")
            continue
        body_lines.append(line)

    finish_entry(len(text.splitlines()) + 1)
    if not entries:
        raise ChangelogParseError("no version headings found")
    return tuple(entries)


def load_changelog() -> tuple[ChangelogEntry, ...]:
    """Read and parse the changelog bundled with the package."""
    text = files(_CHANGELOG_PACKAGE).joinpath(_CHANGELOG_FILE).read_text(encoding="utf-8")
    return parse_changelog(text)


def _split_block(block: str, limit: int) -> list[str]:
    if len(block) <= limit:
        return [block]
    chunks: list[str] = []
    current = ""
    for line in block.splitlines():
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(line) <= limit:
            current = line
            continue
        pieces = split_paragraph_to_sentences(line, max_length=limit)
        chunks.extend(pieces[:-1])
        current = pieces[-1] if pieces else ""
    if current:
        chunks.append(current)
    return chunks


def paginate_markdown(text: str, limit: int = PAGE_CHAR_LIMIT) -> tuple[str, ...]:
    """Split Markdown into non-empty pages no longer than `limit`, keeping blocks together when they fit."""
    if limit <= 0:
        raise ValueError("limit must be positive")
    blocks = [block.strip() for block in re.split(r"\n\s*\n", text.strip()) if block.strip()]
    pages: list[str] = []
    current = ""
    for block in blocks:
        for piece in _split_block(block, limit):
            candidate = f"{current}\n\n{piece}" if current else piece
            if len(candidate) > limit:
                if current:
                    pages.append(current)
                current = piece
            else:
                current = candidate
    if current:
        pages.append(current)
    return tuple(pages)
