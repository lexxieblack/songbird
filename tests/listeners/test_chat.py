"""`on_message` chat listener: gating, reply context, and handler failures."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.db.models.chat.conversation import ConversationScope
from songbird.listeners import chat
from songbird.models.conversation import ChatResult, ChatSource
from songbird.models.server_settings import AISettings, ServerSettings
from tests.support.discord import make_channel, make_guild, make_member, make_message

pytestmark = pytest.mark.discord

Listener = Callable[..., Awaitable[None]]


@asynccontextmanager
async def _session(_services: object) -> AsyncGenerator[object]:
    yield object()


def _listener(bot: SongbirdBot) -> Listener:
    return cast(Listener, vars(bot)["listeners"][0])


def _install_handler(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch, response: str | None = "reply") -> SimpleNamespace:
    service = SimpleNamespace(reply=AsyncMock(return_value=ChatResult(text=response or "")))
    monkeypatch.setattr(bot.services, "chat", service)
    return service


def _management(
    bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch, *, user_banned: bool = False, guild_banned: bool = False
) -> None:
    monkeypatch.setattr(
        bot.services,
        "management",
        SimpleNamespace(
            is_user_banned=AsyncMock(return_value=user_banned),
            is_guild_banned=AsyncMock(return_value=guild_banned),
        ),
    )


def _server_settings(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mention: bool = True,
    reply: bool = True,
) -> None:
    settings = ServerSettings(ai=AISettings(mention_enabled=mention, reply_enabled=reply))
    monkeypatch.setattr(
        bot.services,
        "server_settings",
        SimpleNamespace(get=AsyncMock(return_value=settings)),
    )


def _dm_message(content: str = "hello") -> tuple[discord.Message, AsyncMock]:
    send = AsyncMock()
    channel = MagicMock(spec=discord.DMChannel, send=send, trigger_typing=AsyncMock())
    author: Any = make_member(id=7, bot=False)
    author.name = "bob"
    author.display_name = "Bob"
    message = make_message(content=content, channel=channel, author=author)
    message.guild = None
    message.reference = None
    return message, send


def _guild_message(content: str = "hello", *, mentions: list[Any] | None = None) -> tuple[discord.Message, Any, AsyncMock]:
    send = AsyncMock()
    channel = make_channel(send=send, trigger_typing=AsyncMock())
    channel.name = "general"
    guild: Any = make_guild(leave=AsyncMock())
    guild.id = 3
    guild.name = "Test Guild"
    author: Any = make_member(id=7, bot=False)
    author.name = "bob"
    author.display_name = "Bob"
    message = make_message(content=content, channel=channel, author=author, guild=guild)
    message.mentions = mentions or []
    message.reference = None
    return message, guild, send


def _mention(bot: SongbirdBot, text: str = "hello") -> str:
    assert bot.user is not None
    return f"<@{bot.user.id}> {text}"


async def test_bot_message_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    message, send = _dm_message()
    message.author.bot = True
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


@pytest.mark.parametrize("content", ["", "   ", "\n\t"])
async def test_empty_content_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch, content: str) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    message, send = _dm_message(content=content)
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_attachment_only_dm_is_handled(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch, response="a reply")
    _management(fake_bot, monkeypatch)
    message, send = _dm_message("")
    attachment = SimpleNamespace(filename="cat.png")
    cast(Any, message).attachments = [attachment]
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_awaited_once()
    assert handler.reply.await_args is not None
    kwargs = handler.reply.await_args.kwargs
    assert kwargs["message"] == ""
    assert kwargs["uploads"] == [attachment]
    send.assert_awaited_once()


def _referenced_message(author_id: int, content: str = "") -> discord.Message:
    referenced = make_message(content=content)
    referenced.author = make_member(id=author_id)
    return referenced


async def test_mention_includes_attachments_from_a_referenced_user_message(
    fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch)
    message, _, _ = _guild_message(_mention(fake_bot, "what is this?"), mentions=[fake_bot.user])
    referenced = _referenced_message(999)
    reference_attachment = SimpleNamespace(filename="photo.png")
    cast(Any, referenced).attachments = [reference_attachment]
    cast(Any, message).reference = SimpleNamespace(resolved=referenced, message_id=99)
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_awaited_once()
    assert handler.reply.await_args is not None
    assert handler.reply.await_args.kwargs["uploads"] == [reference_attachment]


async def test_reply_ignores_attachments_on_a_bot_reference(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch)
    message, _, _ = _guild_message("what is this?")
    assert fake_bot.user is not None
    referenced = _referenced_message(fake_bot.user.id)
    cast(Any, referenced).attachments = [SimpleNamespace(filename="reply.txt")]
    cast(Any, message).reference = SimpleNamespace(resolved=referenced, message_id=99)
    cast(Any, message).mentions = [fake_bot.user]
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_awaited_once()
    assert handler.reply.await_args is not None
    assert handler.reply.await_args.kwargs["uploads"] == []


async def test_dm_from_allowed_user_gets_private_chat(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch, response="a reply")
    _management(fake_bot, monkeypatch)
    message, send = _dm_message("hi there")
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_awaited_once()
    assert handler.reply.await_args is not None
    kwargs = handler.reply.await_args.kwargs
    assert kwargs["context"].user_id == 7
    assert kwargs["message"] == "hi there"
    assert kwargs["context"].username == "bob"
    assert kwargs["context"].channel_name == "DM with bob"
    assert kwargs["context"].source is ChatSource.DM
    assert kwargs["context"].scope is ConversationScope.USER

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.args == ("a reply",)


async def test_banned_user_dm_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch, user_banned=True)
    message, send = _dm_message()
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_banned_user_mention_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch, user_banned=True)
    message, _, send = _guild_message(_mention(fake_bot), mentions=[fake_bot.user])
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_guild_message_without_mention_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    message, guild, send = _guild_message()
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_not_awaited()
    guild.leave.assert_not_called()
    send.assert_not_awaited()


async def test_guild_message_mentioning_bot_gets_guild_chat(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch, response="a reply")
    _management(fake_bot, monkeypatch)
    message, _, send = _guild_message(_mention(fake_bot), mentions=[fake_bot.user])
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_awaited_once()
    assert handler.reply.await_args is not None
    kwargs = handler.reply.await_args.kwargs
    assert kwargs["context"].guild_id == 3
    assert kwargs["context"].channel_name == "general"
    assert kwargs["context"].guild_name == "Test Guild"
    assert kwargs["context"].source is ChatSource.MENTION
    assert kwargs["context"].scope is ConversationScope.GUILD
    assert send.await_args is not None
    assert send.await_args.args == ("a reply",)


def _reply_to(message: discord.Message, author_id: int) -> None:
    referenced = make_message(content="the bot's message")
    referenced.author = make_member(id=author_id)
    cast(Any, message).reference = SimpleNamespace(resolved=referenced, message_id=99)


async def test_mention_toggle_off_ignores_mentions(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch, mention=False, reply=True)
    message, _, send = _guild_message(_mention(fake_bot), mentions=[fake_bot.user])
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_reply_to_bot_works_without_a_mention(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch, mention=False, reply=True)
    message, _, send = _guild_message("hello")
    assert fake_bot.user is not None
    _reply_to(message, fake_bot.user.id)
    cast(Any, message).mentions = [fake_bot.user]
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_awaited_once()
    assert handler.reply.await_args is not None
    assert handler.reply.await_args.kwargs["context"].source is ChatSource.REPLY
    send.assert_awaited_once()


async def test_reply_to_bot_without_a_mention_is_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch, mention=True, reply=True)
    message, _, send = _guild_message("hello")
    assert fake_bot.user is not None
    _reply_to(message, fake_bot.user.id)
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_reply_toggle_off_ignores_replies(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch, mention=True, reply=False)
    message, _, send = _guild_message("hello")
    assert fake_bot.user is not None
    _reply_to(message, fake_bot.user.id)
    cast(Any, message).mentions = [fake_bot.user]
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_reply_to_another_user_is_not_a_bot_reply(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch, mention=False, reply=True)
    message, _, send = _guild_message("hello")
    _reply_to(message, 999)
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_cached_reply_to_another_user_is_not_fetched(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch, mention=False, reply=True)
    message, _, send = _guild_message("hello")
    _reply_to(message, 999)
    fetch = AsyncMock()
    cast(Any, message.channel).fetch_message = fetch
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    fetch.assert_not_awaited()
    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_uncached_reply_is_fetched_before_being_ignored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch, mention=False, reply=True)
    message, _, send = _guild_message("hello")
    referenced = make_message(content="from a user")
    referenced.author = make_member(id=999)
    cast(Any, message).reference = SimpleNamespace(resolved=None, message_id=99)
    fetch = AsyncMock(return_value=referenced)
    cast(Any, message.channel).fetch_message = fetch
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    fetch.assert_awaited_once_with(99)
    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_mention_still_works_when_reply_toggle_is_off(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    _server_settings(fake_bot, monkeypatch, mention=True, reply=False)
    message, _, send = _guild_message(_mention(fake_bot), mentions=[fake_bot.user])
    assert fake_bot.user is not None
    _reply_to(message, fake_bot.user.id)
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    handler.reply.assert_awaited_once()
    send.assert_awaited_once()


async def test_mention_is_replaced_with_bot_display_name(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch)
    user = fake_bot.user
    assert user is not None
    message, _, _ = _guild_message(f"<@{user.id}> hello", mentions=[user])
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    assert handler.reply.await_args is not None
    assert handler.reply.await_args.kwargs["message"] == "Songbird hello"


async def test_banned_guild_is_left_on_mention(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    _management(fake_bot, monkeypatch, guild_banned=True)
    message, guild, send = _guild_message(_mention(fake_bot), mentions=[fake_bot.user])
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    guild.leave.assert_awaited_once()
    handler.reply.assert_not_awaited()
    send.assert_not_awaited()


async def test_no_response_sends_fallback(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    _install_handler(fake_bot, monkeypatch, response=None)
    _management(fake_bot, monkeypatch)
    message, send = _dm_message()
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.args == ("My neural pathways got a bit scrambled.",)
    assert isinstance(send.await_args.kwargs["allowed_mentions"], discord.AllowedMentions)


async def test_handler_exception_falls_back_to_error_message(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    handler.reply.side_effect = RuntimeError("llm down")
    _management(fake_bot, monkeypatch)
    message, send = _dm_message()
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    send.assert_awaited_once()
    assert send.await_args is not None
    assert "scrambled" in send.await_args.args[0]


async def test_guild_handler_exception_falls_back_to_error_message(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _install_handler(fake_bot, monkeypatch)
    handler.reply.side_effect = RuntimeError("llm down")
    _management(fake_bot, monkeypatch)
    message, _, send = _guild_message(_mention(fake_bot), mentions=[fake_bot.user])
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    send.assert_awaited_once()
    assert send.await_args is not None
    assert "scrambled" in send.await_args.args[0]


async def test_send_failure_falls_back_to_error_message(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    _install_handler(fake_bot, monkeypatch, response="a reply")
    _management(fake_bot, monkeypatch)
    monkeypatch.setattr(chat, "send_messages", AsyncMock(side_effect=RuntimeError("send failed")))
    message, send = _dm_message()
    chat.load_chat(fake_bot)

    await _listener(fake_bot)(message)

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.args == ("I couldn't deliver my full reply. Please try again.",)
    assert isinstance(send.await_args.kwargs["allowed_mentions"], discord.AllowedMentions)


@pytest.mark.parametrize("channel_cls", [discord.VoiceChannel, discord.ForumChannel])
async def test_other_channel_types_are_ignored(fake_bot: SongbirdBot, channel_cls: type[discord.abc.GuildChannel]) -> None:
    message = make_message(
        content="hello",
        author=make_member(bot=False),
        channel=MagicMock(spec=channel_cls),
    )

    assert await chat._is_message_relevant(fake_bot, message, None) is False


async def test_reply_context_without_reference_is_unchanged() -> None:
    message = make_message()
    message.reference = None

    assert await chat._get_reply_context(message, "hello", None) == "hello"


async def test_reply_context_includes_referenced_message() -> None:
    author: Any = make_member(id=7)
    author.name = "bob"
    author.display_name = "Bob"
    reply_author: Any = make_member(id=8)
    reply_author.name = "alice"
    reply_author.display_name = "Alice"
    referenced = make_message(content="original")
    referenced.author = reply_author

    message = make_message(author=author, reference=SimpleNamespace(resolved=referenced, message_id=99))

    text = await chat._get_reply_context(message, "current", referenced)

    assert "<message>current</message>" in text
    assert "<reply_message>original</reply_message>" in text
    assert "Message from Bob" in text
    assert "In reply to Alice's message" in text


async def test_reply_context_notes_deleted_message() -> None:
    deleted = MagicMock(spec=discord.DeletedReferencedMessage)
    message = make_message(
        author=make_member(),
        reference=SimpleNamespace(resolved=deleted, message_id=99),
    )

    assert (await chat._get_reply_context(message, "current", deleted)).endswith("In reply to a deleted message")


async def test_reply_context_fetches_uncached_reference() -> None:
    # Regression: an uncached reply target was silently dropped from the prompt.
    author: Any = make_member(id=7)
    author.name = "bob"
    author.display_name = "Bob"
    reply_author: Any = make_member(id=8)
    reply_author.name = "alice"
    reply_author.display_name = "Alice"
    referenced: Any = make_message(content="original")
    referenced.author = reply_author

    message: Any = cast(Any, make_message(author=author))
    message.reference = SimpleNamespace(resolved=None, message_id=99)
    message.channel = SimpleNamespace(fetch_message=AsyncMock(return_value=referenced))

    reference = await chat._resolve_reference(message)
    text = await chat._get_reply_context(message, "current", reference)

    message.channel.fetch_message.assert_awaited_once_with(99)
    assert "<reply_message>original</reply_message>" in text


async def test_reply_context_marks_unavailable_reference() -> None:
    message: Any = cast(Any, make_message(author=make_member()))
    message.reference = SimpleNamespace(resolved=None, message_id=99)
    message.channel = SimpleNamespace(fetch_message=AsyncMock(side_effect=discord.NotFound(MagicMock(), "gone")))

    reference = await chat._resolve_reference(message)

    assert (await chat._get_reply_context(message, "current", reference)).endswith(
        "In reply to a message that is no longer available"
    )
