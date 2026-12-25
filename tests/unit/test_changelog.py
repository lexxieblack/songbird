"""Changelog parsing and Markdown pagination."""

from datetime import date

import pytest

from songbird import __version__
from songbird.changelog import (
    ChangelogEntry,
    ChangelogParseError,
    load_changelog,
    paginate_markdown,
    parse_changelog,
)


def test_parse_changelog_reads_newest_first_entries() -> None:
    text = "## 4.1.0 — 2026-03-01\n\n### New\n- Search improvements\n\n## 4.0.0 — 2026-02-01\n\nFirst rewrite notes\n"

    entries = parse_changelog(text)

    assert entries == (
        ChangelogEntry(version="4.1.0", released=date(2026, 3, 1), body="### New\n- Search improvements"),
        ChangelogEntry(version="4.0.0", released=date(2026, 2, 1), body="First rewrite notes"),
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no version headings found"),
        ("Intro text\n## 4.0.0 — 2026-02-01\nNotes", "notes must start with a version heading"),
        ("## 4.0 — 2026-02-01\nNotes", "expected a heading like"),
        ("## 04.0.0 — 2026-02-01\nNotes", "invalid semantic version"),
        ("## 4.0.0 - 2026-02-01\nNotes", "expected a heading like"),
        ("## 4.0.0 — 2026-99-99\nNotes", "invalid release date"),
        ("## 4.0.0 — 2026-02-01\nNotes\n\n## 4.1.0 — 2026-03-01\nMore", "newest first"),
        ("## 4.0.0 — 2026-02-01\nNotes\n## 4.0.0 — 2026-03-01\nMore", "duplicate version"),
        ("## 4.0.0 — 2026-02-01\n\n## 3.9.0 — 2026-01-01\nNotes", "has no notes"),
    ],
)
def test_parse_changelog_rejects_malformed_input(text: str, message: str) -> None:
    with pytest.raises(ChangelogParseError, match=message):
        parse_changelog(text)


def test_packaged_changelog_starts_with_the_current_version() -> None:
    entries = load_changelog()

    assert entries[0].version == __version__
    assert entries[0].released == date(2026, 12, 25)
    assert entries[0].body


def test_paginate_markdown_keeps_short_notes_as_one_page() -> None:
    assert paginate_markdown("### New\n- One\n- Two") == ("### New\n- One\n- Two",)


def test_paginate_markdown_packs_blocks_without_exceeding_the_limit() -> None:
    text = "\n\n".join(f"Block {index}: " + "word " * 6 for index in range(8))

    pages = paginate_markdown(text, limit=70)

    assert len(pages) > 1
    assert all(0 < len(page) <= 70 for page in pages)
    assert " ".join("\n\n".join(pages).split()) == " ".join(text.split())


def test_paginate_markdown_splits_a_single_long_line_without_losing_words() -> None:
    text = " ".join(f"item{index}" for index in range(100))

    pages = paginate_markdown(text, limit=80)

    assert len(pages) > 1
    assert all(0 < len(page) <= 80 for page in pages)
    assert " ".join(pages).split() == text.split()


@pytest.mark.parametrize("limit", [0, -1])
def test_paginate_markdown_rejects_non_positive_limits(limit: int) -> None:
    with pytest.raises(ValueError, match="limit must be positive"):
        paginate_markdown("notes", limit=limit)
