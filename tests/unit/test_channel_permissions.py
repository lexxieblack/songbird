"""Shared channel permission checks used by blackwall and server settings."""

from typing import Any, cast
from unittest.mock import MagicMock

import discord
from tests.support.discord import make_guild, make_member

from songbird.utils.permissions import missing_channel_permissions

REQUIRED = ["view_channel", "send_messages", "embed_links", "attach_files"]


class SimplePermissions:
    def __init__(self, **values: bool) -> None:
        for name, value in values.items():
            setattr(self, name, value)


def _thread(**overrides: Any) -> Any:
    values: dict[str, Any] = {"archived": False, "locked": False}
    values.update(overrides)
    return MagicMock(spec=discord.Thread, **values)


_UNSET = object()


def _guild(channel: Any, *, me: Any = _UNSET) -> discord.Guild:
    guild = cast(Any, make_guild())
    guild.get_channel.return_value = None
    guild.get_channel_or_thread.return_value = channel
    guild.me = make_member() if me is _UNSET else me
    return cast(discord.Guild, guild)


def test_thread_checks_the_thread_permission() -> None:
    thread = _thread()
    thread.permissions_for.return_value = SimplePermissions(
        view_channel=True,
        send_messages_in_threads=False,
        embed_links=True,
        attach_files=True,
    )

    error = missing_channel_permissions(_guild(thread), 10, REQUIRED)

    assert error is not None
    assert "Send Messages In Threads" in error


def test_archived_thread_is_rejected() -> None:
    thread = _thread(archived=True)

    error = missing_channel_permissions(_guild(thread), 10, REQUIRED)

    assert error is not None
    assert "archived" in error


def test_locked_thread_is_rejected() -> None:
    thread = _thread(locked=True)

    error = missing_channel_permissions(_guild(thread), 10, REQUIRED)

    assert error is not None
    assert "locked" in error


def test_thread_passes_when_all_permissions_are_granted() -> None:
    thread = _thread()
    thread.permissions_for.return_value = SimplePermissions(
        view_channel=True,
        send_messages_in_threads=True,
        embed_links=True,
        attach_files=True,
    )

    assert missing_channel_permissions(_guild(thread), 10, REQUIRED) is None


def test_non_text_channel_is_rejected() -> None:
    channel = MagicMock(spec=discord.VoiceChannel)

    error = missing_channel_permissions(_guild(channel), 10, REQUIRED)

    assert error is not None
    assert "not a text, news, or thread channel" in error


def test_text_channel_lists_the_missing_permission() -> None:
    channel = MagicMock(spec=discord.TextChannel)
    channel.permissions_for.return_value = SimplePermissions(
        view_channel=True,
        send_messages=False,
        embed_links=True,
        attach_files=True,
    )
    guild = cast(Any, _guild(channel))
    guild.get_channel.return_value = channel

    error = missing_channel_permissions(guild, 10, REQUIRED)

    assert error == "The bot is missing required permissions in <#10>: Send Messages. Grant them and try again."


def test_missing_guild_member_is_reported() -> None:
    guild = _guild(_thread(), me=None)

    error = missing_channel_permissions(guild, 10, REQUIRED)

    assert error is not None
    assert "not a member" in error
