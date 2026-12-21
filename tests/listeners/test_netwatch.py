"""NetWatch listener gating and delivery."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.listeners import member_events
from songbird.listeners import netwatch as netwatch_listener
from songbird.models.server_settings import NetWatchSettings, ServerSettings
from tests.support.discord import make_channel, make_guild, make_member, make_message

pytestmark = pytest.mark.discord

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
Listener = Callable[..., Awaitable[None]]


def _guild(guild_id: int = 1) -> discord.Guild:
    return make_guild(id=guild_id, name="Test", afk_channel=None)


def _member(**overrides: Any) -> discord.Member:
    values: dict[str, Any] = {
        "id": 7,
        "bot": False,
        "mention": "<@7>",
        "name": "bob",
        "display_name": "Bob",
        "created_at": NOW - timedelta(days=30),
        "joined_at": NOW - timedelta(days=10),
        "display_avatar": SimpleNamespace(url="https://example.com/avatar.png"),
        "guild": _guild(),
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
        "guild": _guild(),
    }
    values.update(overrides)
    return make_message(**values)


def _settings(**netwatch_overrides: Any) -> ServerSettings:
    return ServerSettings(netwatch=NetWatchSettings(**netwatch_overrides))


def _channel() -> Any:
    return make_channel(id=50, send=AsyncMock())


def _install(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
    *,
    settings: ServerSettings | None = None,
    channel: discord.TextChannel | None = None,
) -> SimpleNamespace:
    service = SimpleNamespace(
        get=AsyncMock(return_value=settings or ServerSettings()),
        clear_log_channel=AsyncMock(),
    )
    monkeypatch.setattr(bot.services, "server_settings", service)
    if channel is not None:
        monkeypatch.setattr(bot, "get_channel", lambda _channel_id: channel)
    monkeypatch.setattr(member_events, "BAN_WAIT_SECONDS", 0)
    netwatch_listener.load_netwatch_listener(bot)
    return service


def _listener(bot: SongbirdBot, name: str) -> Listener:
    return cast(Listener, next(listener for listener in vars(bot)["listeners"] if listener.__name__ == name))


def _sent_embed(channel: Any) -> discord.Embed:
    assert channel.send.await_count == 1
    return cast(discord.Embed, channel.send.await_args.kwargs["embed"])


async def test_member_join_sends_to_the_member_log(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(member_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_member_join")(_member())

    assert _sent_embed(channel).title == "Member Joined"
    mentions = channel.send.await_args.kwargs["allowed_mentions"]
    assert mentions.everyone is False
    assert mentions.users is False
    assert mentions.roles is False


async def test_member_join_without_a_channel_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, channel=channel)

    await _listener(fake_bot, "on_member_join")(_member())

    channel.send.assert_not_awaited()


async def test_ban_wins_over_the_remove_log(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(member_log_channel_id=50), channel=channel)
    member = _member()
    user = make_member(id=member.id)

    await _listener(fake_bot, "on_member_ban")(member.guild, user)
    await _listener(fake_bot, "on_member_remove")(member)

    assert _sent_embed(channel).title == "Member Banned"


async def test_regular_leave_is_left(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(member_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_member_remove")(_member())

    assert _sent_embed(channel).title == "Member Left"


async def test_message_delete_is_logged(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_message_delete")(_message())

    assert "Message Deleted in" in (_sent_embed(channel).description or "")


async def test_bot_message_delete_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_message_delete")(_message(author=_member(bot=True)))

    channel.send.assert_not_awaited()


async def test_message_log_channel_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_message_delete")(_message(channel=make_channel(id=50)))

    channel.send.assert_not_awaited()


async def test_embed_only_edit_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)
    message = _message()

    await _listener(fake_bot, "on_message_edit")(message, message)

    channel.send.assert_not_awaited()


async def test_content_edit_is_logged(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_message_edit")(_message(content="before"), _message(content="after"))

    assert "Message Edited in" in (_sent_embed(channel).description or "")


async def test_bulk_delete_filters_bots(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_bulk_message_delete")([_message(id=1), _message(id=2, author=_member(bot=True))])

    embed = _sent_embed(channel)
    assert "1 message was" in (embed.description or "")
    assert channel.send.await_args.kwargs["file"] is not None


async def test_voice_join_is_logged(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(voice_log_channel_id=50), channel=channel)
    voice = SimpleNamespace(mention="#voice")

    await _listener(fake_bot, "on_voice_state_update")(
        _member(),
        SimpleNamespace(channel=None),
        SimpleNamespace(channel=voice),
    )

    assert _sent_embed(channel).title == "Voice Joined"


async def test_afk_move_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(voice_log_channel_id=50), channel=channel)
    guild: Any = _guild()
    afk = SimpleNamespace(mention="#afk")
    guild.afk_channel = afk
    member = _member(guild=guild)

    await _listener(fake_bot, "on_voice_state_update")(
        member,
        SimpleNamespace(channel=SimpleNamespace(mention="#voice")),
        SimpleNamespace(channel=afk),
    )

    channel.send.assert_not_awaited()


async def test_channel_delete_clears_the_setting(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _install(fake_bot, monkeypatch)
    channel = make_channel(id=50, guild=_guild())

    await _listener(fake_bot, "on_guild_channel_delete")(channel)

    service.clear_log_channel.assert_awaited_once_with(1, 50)


async def test_ignored_message_channel_is_not_logged(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    channel = _channel()
    _install(
        fake_bot,
        monkeypatch,
        settings=_settings(message_log_channel_id=50, message_log_ignored_channel_ids=[5]),
        channel=channel,
    )

    await _listener(fake_bot, "on_message_delete")(_message(channel=make_channel(id=5)))

    channel.send.assert_not_awaited()


async def test_thread_inherits_its_parent_channel_ignore(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    channel = _channel()
    _install(
        fake_bot,
        monkeypatch,
        settings=_settings(message_log_channel_id=50, message_log_ignored_channel_ids=[5]),
        channel=channel,
    )
    thread = make_channel(id=6, type=discord.ChannelType.public_thread, parent_id=5)

    await _listener(fake_bot, "on_message_delete")(_message(channel=thread))

    channel.send.assert_not_awaited()


async def test_voice_move_involving_an_ignored_channel_is_not_logged(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    channel = _channel()
    _install(
        fake_bot,
        monkeypatch,
        settings=_settings(voice_log_channel_id=50, voice_log_ignored_channel_ids=[5]),
        channel=channel,
    )

    await _listener(fake_bot, "on_voice_state_update")(
        _member(),
        SimpleNamespace(channel=SimpleNamespace(id=5, mention="#ignored")),
        SimpleNamespace(channel=SimpleNamespace(id=6, mention="#general")),
    )

    channel.send.assert_not_awaited()


def _role(role_id: int, *, default: bool = False) -> Any:
    return SimpleNamespace(id=role_id, mention=f"<@&{role_id}>", is_default=lambda: default)


async def test_member_leave_log_includes_roles(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(member_log_channel_id=50), channel=channel)
    member = _member(roles=[_role(1, default=True), _role(7)])

    await _listener(fake_bot, "on_member_remove")(member)

    embed = _sent_embed(channel)
    roles = next(field.value for field in embed.fields if field.name == "Roles")
    assert "<@&7>" in roles
    assert "<@&1>" not in roles


async def test_member_ban_log_includes_roles(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(member_log_channel_id=50), channel=channel)
    member = _member(roles=[_role(1, default=True), _role(9)])

    await _listener(fake_bot, "on_member_ban")(member.guild, make_member(id=member.id))
    await _listener(fake_bot, "on_member_remove")(member)

    embed = _sent_embed(channel)
    assert embed.title == "Member Banned"
    assert "<@&9>" in next(field.value for field in embed.fields if field.name == "Roles")


async def test_attachment_only_edit_is_logged(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)
    before = _message(content="same", attachments=[SimpleNamespace(filename="a.png")])
    after = _message(content="same", attachments=[SimpleNamespace(filename="b.png")])

    await _listener(fake_bot, "on_message_edit")(before, after)

    assert "Message Edited in" in (_sent_embed(channel).description or "")


async def test_webhook_message_delete_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_message_delete")(_message(webhook_id=99))

    channel.send.assert_not_awaited()


async def test_webhook_message_edit_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_message_edit")(
        _message(content="before", webhook_id=99),
        _message(content="after", webhook_id=99),
    )

    channel.send.assert_not_awaited()


async def test_non_text_log_channel_is_skipped(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    _install(fake_bot, monkeypatch, settings=_settings(member_log_channel_id=50))
    non_text = SimpleNamespace(send=AsyncMock())
    monkeypatch.setattr(fake_bot, "get_channel", lambda _channel_id: non_text)

    await _listener(fake_bot, "on_member_join")(_member())

    non_text.send.assert_not_awaited()


async def test_log_send_error_is_suppressed(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    channel.send.side_effect = discord.HTTPException(MagicMock(), "boom")
    _install(fake_bot, monkeypatch, settings=_settings(member_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_member_join")(_member())

    channel.send.assert_awaited_once()


async def test_empty_bulk_delete_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_bulk_message_delete")([])

    channel.send.assert_not_awaited()


async def test_bulk_delete_with_only_bot_messages_is_ignored(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_bulk_message_delete")([_message(id=1, author=_member(bot=True))])

    channel.send.assert_not_awaited()


async def test_bulk_delete_with_only_webhook_messages_is_ignored(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(message_log_channel_id=50), channel=channel)

    await _listener(fake_bot, "on_bulk_message_delete")([_message(id=1, webhook_id=99)])

    channel.send.assert_not_awaited()


async def test_bot_member_join_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(member_log_channel_id=50), channel=channel)
    assert fake_bot.user is not None

    await _listener(fake_bot, "on_member_join")(_member(id=fake_bot.user.id))

    channel.send.assert_not_awaited()


async def test_bot_member_remove_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(member_log_channel_id=50), channel=channel)
    assert fake_bot.user is not None

    await _listener(fake_bot, "on_member_remove")(_member(id=fake_bot.user.id))

    channel.send.assert_not_awaited()


async def test_bot_voice_update_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = _channel()
    _install(fake_bot, monkeypatch, settings=_settings(voice_log_channel_id=50), channel=channel)
    assert fake_bot.user is not None

    await _listener(fake_bot, "on_voice_state_update")(
        _member(id=fake_bot.user.id),
        SimpleNamespace(channel=None),
        SimpleNamespace(channel=SimpleNamespace(mention="#voice")),
    )

    channel.send.assert_not_awaited()


async def test_thread_delete_clears_the_setting(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _install(fake_bot, monkeypatch)
    thread = make_channel(id=50, guild=_guild())

    await _listener(fake_bot, "on_thread_delete")(thread)

    service.clear_log_channel.assert_awaited_once_with(1, 50)
