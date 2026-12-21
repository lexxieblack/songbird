"""Log embed formatting."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest

import songbird.ui.logs as logs_module
from songbird.ui.logs import (
    bulk_deleted_embed,
    member_joined_embed,
    member_left_embed,
    message_deleted_embed,
    message_edited_embed,
    voice_state_embed,
)
from songbird.utils.constants import Text
from tests.support.discord import make_channel, make_guild, make_member, make_message

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class _FrozenDateTime(datetime):
    @classmethod
    def now(cls, _tz: Any = None) -> Any:
        return NOW


def _freeze_now(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logs_module, "datetime", _FrozenDateTime)


def _member(**overrides: Any) -> discord.Member:
    values: dict[str, Any] = {
        "id": 1,
        "bot": False,
        "mention": "<@1>",
        "name": "bob",
        "display_name": "Bob",
        "created_at": NOW - timedelta(days=30),
        "joined_at": NOW - timedelta(days=10),
        "display_avatar": SimpleNamespace(url="https://example.com/avatar.png"),
    }
    values.update(overrides)
    return make_member(**values)


def _message(**overrides: Any) -> discord.Message:
    values: dict[str, Any] = {
        "id": 10,
        "content": "hello",
        "created_at": NOW,
        "edited_at": NOW,
        "author": _member(),
        "channel": make_channel(id=5, mention="#general"),
        "guild": make_guild(id=1, name="Test"),
    }
    values.update(overrides)
    return make_message(**values)


def _fields(embed: discord.Embed) -> dict[str, str]:
    return {field.name: field.value for field in embed.fields}


def _state(channel: Any) -> discord.VoiceState:
    return cast(discord.VoiceState, SimpleNamespace(channel=channel))


def test_new_account_join_is_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    _freeze_now(monkeypatch)
    member = _member(created_at=NOW - timedelta(days=2))

    embed = member_joined_embed(member)

    assert "New account" in (embed.description or "")
    assert "2 days" in _fields(embed)["Account age"]


def test_bot_join_uses_the_bot_badge_and_skips_the_warning() -> None:
    member = _member(bot=True, created_at=NOW - timedelta(days=1))

    embed = member_joined_embed(member)

    assert "New account" not in (embed.description or "")
    assert embed.author is not None
    assert (embed.author.name or "").startswith("<:bot:")


def test_member_leave_shows_time_on_server(monkeypatch: pytest.MonkeyPatch) -> None:
    _freeze_now(monkeypatch)
    embed = member_left_embed(_member(), banned=False)

    assert embed.title == "Member Left"
    assert "10 days" in _fields(embed)["Time on server"]


def test_member_ban_is_distinct() -> None:
    embed = member_left_embed(_member(), banned=True)

    assert embed.title == "Member Banned"
    assert "was banned" in (embed.description or "")


def test_deleted_message_inlines_short_content() -> None:
    embed, file = message_deleted_embed(_message(content="hello there"))

    assert file is None
    assert embed.timestamp is None
    assert "hello there" in (embed.description or "")


def test_deleted_message_attaches_long_content() -> None:
    embed, file = message_deleted_embed(_message(content="x" * 1200))

    assert file is not None
    assert file.filename == "deleted-10.txt"
    assert "Full content attached" in (embed.description or "")


def test_deleted_message_marks_uncached_content() -> None:
    embed, file = message_deleted_embed(_message(content=None))

    assert file is None
    assert "not cached" in (embed.description or "")


def test_deleted_message_caps_the_attachment_list() -> None:
    attachments = [SimpleNamespace(filename=f"att-{index}.txt") for index in range(12)]

    embed, file = message_deleted_embed(_message(attachments=attachments))

    description = embed.description or ""
    assert file is None
    assert "att-9.txt" in description
    assert "att-10.txt" not in description
    assert "… and 2 more" in description


def test_deleted_message_reports_embeds_and_stickers() -> None:
    embed, _file = message_deleted_embed(_message(embeds=[discord.Embed()], stickers=[SimpleNamespace(name="wave")]))

    description = embed.description or ""
    assert "**Embeds:** 1" in description
    assert "**Stickers:** wave" in description


def test_deleted_message_distinguishes_empty_from_uncached_content() -> None:
    embed, file = message_deleted_embed(_message(content=""))

    assert file is None
    assert "No text content" in (embed.description or "")
    assert "not cached" not in (embed.description or "")


def test_deleted_message_neutralizes_inner_code_fences() -> None:
    embed, file = message_deleted_embed(_message(content="```md\ncode\n```"))

    assert file is None
    assert "```md" not in (embed.description or "")
    neutral = Text.ZERO_WIDTH_SPACE
    assert f"`{neutral}`{neutral}`md" in (embed.description or "")


def test_edited_message_neutralizes_inner_code_fences() -> None:
    embed, file = message_edited_embed(
        _message(content="```\nold\n```"),
        _message(content="```\nnew\n```"),
    )

    assert file is None
    neutral = Text.ZERO_WIDTH_SPACE
    assert f"`{neutral}`{neutral}`" in (embed.description or "")


def test_edited_message_attaches_a_file_for_a_large_diff() -> None:
    embed, file = message_edited_embed(_message(content="x" * 2000), _message(content="y" * 2000))

    assert file is not None
    assert file.filename == "edit-10.diff"
    assert "Full diff attached" in (embed.description or "")


def test_edited_message_shows_only_content_when_attachments_are_unchanged() -> None:
    attachment = SimpleNamespace(filename="same.png")
    embed, file = message_edited_embed(
        _message(content="before", attachments=[attachment]),
        _message(content="after", attachments=[attachment]),
    )

    assert file is None
    assert "```diff" in (embed.description or "")
    assert "Attachments before" not in (embed.description or "")


def test_edited_message_shows_only_attachments_when_content_is_unchanged() -> None:
    embed, file = message_edited_embed(
        _message(content="same", attachments=[SimpleNamespace(filename="old.png")]),
        _message(content="same", attachments=[SimpleNamespace(filename="new.png")]),
    )

    assert file is None
    assert "```diff" not in (embed.description or "")
    assert "old.png" in (embed.description or "")
    assert "new.png" in (embed.description or "")


def test_bulk_delete_attaches_a_file() -> None:
    channel = make_channel(id=5, mention="#general")
    messages = [_message(id=1), _message(id=2)]

    embed, file = bulk_deleted_embed(channel, messages)

    assert file is not None
    assert file.filename == "purge-5.txt"
    assert "2 messages" in (embed.description or "")


def test_voice_join_leave_and_move() -> None:
    joined = voice_state_embed(_member(), _state(None), _state(SimpleNamespace(mention="#voice")))
    left = voice_state_embed(_member(), _state(SimpleNamespace(mention="#voice")), _state(None))
    moved = voice_state_embed(
        _member(),
        _state(SimpleNamespace(mention="#one")),
        _state(SimpleNamespace(mention="#two")),
    )

    assert joined is not None and joined.title == "Voice Joined"
    assert left is not None and left.title == "Voice Left"
    assert moved is not None and moved.title == "Voice Moved"


def test_voice_mute_change_is_not_logged() -> None:
    channel = SimpleNamespace(mention="#voice")

    assert voice_state_embed(_member(), _state(channel), _state(channel)) is None


def _role(role_id: int, *, default: bool = False) -> Any:
    return SimpleNamespace(
        id=role_id,
        mention=f"<@&{role_id}>",
        is_default=lambda: default,
    )


@pytest.mark.parametrize("banned", [False, True])
def test_member_left_embed_shows_roles_without_everyone(banned: bool) -> None:
    member = _member(roles=[_role(1, default=True), _role(7), _role(8)])

    roles = _fields(member_left_embed(member, banned=banned))["Roles"]

    assert "<@&7>" in roles
    assert "<@&8>" in roles
    assert "<@&1>" not in roles


def test_member_leave_role_list_is_capped() -> None:
    member = _member(roles=[_role(role_id) for role_id in range(2, 20)])

    embed = member_left_embed(member, banned=False)

    roles = _fields(embed)["Roles"]
    assert "… and 3 more" in roles
