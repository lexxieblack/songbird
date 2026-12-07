"""`LLMCog` slash commands: deferral, ban checks, handlers and follow-ups."""

from typing import Any, cast
from unittest.mock import AsyncMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.cogs.llm import LLMCog
from songbird.models.conversation import ChatResult
from songbird.models.user_settings import UserSettings
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx

pytestmark = pytest.mark.discord


def _fake(ctx: discord.ApplicationContext) -> FakeCtx:
    return cast(FakeCtx, ctx)


def _set_author_names(ctx: FakeCtx, *, user_id: int | None = None) -> None:
    author = cast(Any, ctx.author)
    if user_id is not None:
        author.id = user_id
    author.name = "lexxie"
    author.display_name = "Lexxie"
    cast(Any, ctx.guild).name = "Guild"
    cast(Any, ctx.channel).name = "general"


def _capture_send(ctx: FakeCtx) -> AsyncMock:
    # `followup.send` is called positionally by these commands; the shared fake only takes kwargs.
    send = AsyncMock()
    setattr(ctx.followup, "send", send)  # noqa: B010 - mypy forbids assigning a method
    return send


class FakeSummary:
    def __init__(self, result: str | None) -> None:
        self.result = result
        self.error: Exception | None = None
        self.texts: list[str] = []

    async def generate(self, text: str) -> str | None:
        if self.error is not None:
            raise self.error
        self.texts.append(text)
        return self.result


class FakeQuickchat:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.messages: list[str] = []

    async def generate(self, message: str) -> str:
        self.messages.append(message)
        return self.answer


class FakeChatService:
    def __init__(self, answer: str | None = None, memory_id: int | None = None) -> None:
        self.answer = answer
        self.memory_id = memory_id
        self.error: Exception | None = None
        self.calls: list[dict[str, Any]] = []

    async def reply(self, *, context: Any, message: str) -> ChatResult:
        if self.error is not None:
            raise self.error
        self.calls.append({"context": context, "message": message})
        return ChatResult(text=self.answer or "", memory_id=self.memory_id)


@pytest.fixture
def cog(fake_bot: SongbirdBot) -> LLMCog:
    return LLMCog(fake_bot)


async def test_summary_defers_and_truncates_followup(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeSummary("x" * 2100)
    monkeypatch.setattr(cog, "summary_handler", handler)
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)

    await invoke(cog, "summary", fake_ctx, text="long text")

    assert ctx.defer_calls == [{}]
    assert handler.texts == ["long text"]
    send.assert_awaited_once()
    call = send.await_args
    assert call is not None
    args, kwargs = call
    assert len(args[0]) == 2000
    assert args[0].endswith("...")
    assert isinstance(kwargs["allowed_mentions"], discord.AllowedMentions)


async def test_summary_with_no_text_uses_empty_string(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeSummary("summary")
    monkeypatch.setattr(cog, "summary_handler", handler)
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)

    await invoke(cog, "summary", fake_ctx, text=None)

    assert handler.texts == [""]
    assert send.await_args is not None
    assert send.await_args.args[0] == "summary"


async def test_summary_with_nothing_to_summarize_deletes_followup(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    monkeypatch.setattr(cog, "summary_handler", FakeSummary(None))
    ctx = _fake(fake_ctx)

    await invoke(cog, "summary", fake_ctx, text="")

    assert ctx.delete_calls == [{}]


async def test_summary_failure_sends_error(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeSummary("unused")
    handler.error = RuntimeError("llm down")
    monkeypatch.setattr(cog, "summary_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "summary", fake_ctx, text="text")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Summarization failed."
    assert ctx.last_ephemeral is True


async def test_quickchat_sends_answer(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeQuickchat("42")
    monkeypatch.setattr(cog, "quickchat_handler", handler)
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)

    await invoke(cog, "quickchat", fake_ctx, question="meaning")

    assert ctx.defer_calls == [{}]
    assert handler.messages == ["meaning"]
    assert send.await_args is not None
    assert send.await_args.args[0] == "42"


async def test_chat_passes_guild_and_channel_context(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)
    _set_author_names(ctx, user_id=7)
    send = _capture_send(ctx)
    conversation = FakeChatService("hi there")
    monkeypatch.setattr(cog.bot.services, "chat", conversation)

    await invoke(cog, "chat", fake_ctx, message="hello")

    assert ctx.defer_calls == [{"ephemeral": True}]
    call = conversation.calls[0]
    assert call["context"].user_id == 7
    assert call["message"] == "hello"
    assert call["context"].username == "lexxie"
    assert call["context"].display_name == "Lexxie"
    assert call["context"].guild_name == "Guild"
    assert call["context"].channel_name == "general"
    assert send.await_args is not None
    assert send.await_args.args[0] == "hi there"


async def test_chat_without_answer_deletes_followup(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    conversation = FakeChatService(None)
    ctx = _fake(fake_ctx)
    _set_author_names(ctx)
    monkeypatch.setattr(cog.bot.services, "chat", conversation)

    await invoke(cog, "chat", fake_ctx, message="hello")

    assert ctx.delete_calls == [{}]


async def test_chat_failure_sends_error(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    conversation = FakeChatService("unused")
    conversation.error = RuntimeError("boom")
    ctx = _fake(fake_ctx)
    _set_author_names(ctx)
    monkeypatch.setattr(cog.bot.services, "chat", conversation)

    await invoke(cog, "chat", fake_ctx, message="hello")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Chat failed."


async def test_chat_attaches_the_memory_button(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)
    _set_author_names(ctx)
    conversation = FakeChatService("hi there", memory_id=12)
    monkeypatch.setattr(cog.bot.services, "chat", conversation)
    send = _capture_send(ctx)

    await invoke(cog, "chat", fake_ctx, message="hello")

    assert send.await_args is not None
    assert send.await_args.kwargs["view"] is not None


async def test_chat_sends_the_one_time_hint(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)
    _set_author_names(ctx)
    conversation = FakeChatService("hi there")
    monkeypatch.setattr(cog.bot.services, "chat", conversation)
    monkeypatch.setattr(cog.bot.services.user_settings, "get", AsyncMock(return_value=UserSettings(chat_hint_seen=False)))
    update = AsyncMock(return_value=UserSettings(chat_hint_seen=True))
    monkeypatch.setattr(cog.bot.services.user_settings, "update", update)
    send = _capture_send(ctx)

    await invoke(cog, "chat", fake_ctx, message="hello")

    assert send.await_count == 2
    assert send.await_args is not None
    assert "private by default" in send.await_args.args[0]
    update.assert_awaited_once()
