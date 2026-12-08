import os
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from songbird.utils.prompts import (
    PromptNotFoundError,
    build_context_block,
    get_system_prompt,
    load_prompt,
)

PROMPTS = ["persona.md", "dev-persona.md", "summary.md", "quickchat.md"]


@pytest.mark.parametrize("name", PROMPTS)
def test_packaged_prompt_loads(name: str) -> None:
    assert load_prompt(name).strip()


def test_persona_stays_within_budget() -> None:
    assert len(load_prompt("persona.md")) <= 7000


def test_load_prompt_reads_an_absolute_path(tmp_path: Path) -> None:
    prompt_file = tmp_path / "prompt.md"
    prompt_file.write_text("line one\nline two\n", encoding="utf-8")

    assert load_prompt(prompt_file) == "line one\nline two\n"


def test_load_prompt_raises_for_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(PromptNotFoundError, match="Prompt file not found"):
        load_prompt(tmp_path / "missing.md")


def test_load_prompt_caches_until_the_mtime_changes(tmp_path: Path) -> None:
    prompt_file = tmp_path / "prompt.md"
    first_mtime = time.time() - 10
    prompt_file.write_text("first", encoding="utf-8")
    os.utime(prompt_file, (first_mtime, first_mtime))

    assert load_prompt(prompt_file, reload=True) == "first"

    prompt_file.write_text("second", encoding="utf-8")
    os.utime(prompt_file, (first_mtime, first_mtime))
    assert load_prompt(prompt_file, reload=True) == "first"

    later_mtime = first_mtime + 10
    os.utime(prompt_file, (later_mtime, later_mtime))
    assert load_prompt(prompt_file, reload=True) == "second"


def test_get_system_prompt_strips_whitespace(tmp_path: Path) -> None:
    prompt_file = tmp_path / "prompt.md"
    prompt_file.write_text("\n  persona  \n", encoding="utf-8")

    assert get_system_prompt(str(prompt_file)) == "persona"


@pytest.mark.parametrize(
    ("guild_name", "channel_name", "expected_lines"),
    [
        (None, None, ["Scope: direct message", "User: alice (ID: 1)"]),
        ("Night City", "general", ["Scope: guild channel", "Server: Night City", "Channel: general"]),
    ],
)
def test_build_context_block(guild_name: str | None, channel_name: str | None, expected_lines: list[str]) -> None:
    block = build_context_block(
        user_id=1,
        username="alice",
        guild_name=guild_name,
        channel_name=channel_name,
        now=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
    )

    assert block.startswith("<context>\n")
    assert block.endswith("\n</context>")
    assert "2026-01-01 12:00:00 UTC" in block
    for line in expected_lines:
        assert line in block
