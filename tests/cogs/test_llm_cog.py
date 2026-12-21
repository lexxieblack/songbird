"""`LLMCog` slash commands: deferral, ban checks, handlers and follow-ups."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.cogs.llm import LLMCog
from songbird.db.models.registry.user_settings import UpdateUserSettings
from songbird.models.attachments import AttachedText, AttachmentBatch
from songbird.models.conversation import ChatResult
from songbird.models.llm import LLMResult, LLMSource
from songbird.models.user_settings import UserSettings
from songbird.ui.views.memory import MemoryButtonView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx
from tests.ui.fakes import FakeInteraction, as_interaction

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
    def __init__(
        self,
        result: str | None,
        *,
        urls_requested: bool = False,
        url_context_attempted: bool | None = None,
        urls_read: bool = False,
        failed_urls: list[str] | None = None,
    ) -> None:
        self.result = result
        self.urls_requested = urls_requested
        self.url_context_attempted = urls_requested if url_context_attempted is None else url_context_attempted
        self.urls_read = urls_read
        self.failed_urls = failed_urls or []
        self.error: Exception | None = None
        self.texts: list[str] = []
        self.toolsets: list[object | None] = []
        self.attachments: list[object] = []

    async def generate(
        self,
        text: str,
        *,
        toolset: object | None = None,
        attachments: object | None = None,
    ) -> LLMResult | None:
        self.toolsets.append(toolset)
        self.attachments.append(attachments)
        if self.error is not None:
            raise self.error
        self.texts.append(text)
        if self.result is None:
            return None
        return LLMResult(
            text=self.result,
            urls_requested=self.urls_requested,
            url_context_attempted=self.url_context_attempted,
            urls_read=self.urls_read,
            failed_urls=self.failed_urls,
        )


class FakeQuickchat:
    def __init__(self, answer: str, sources: list[LLMSource] | None = None) -> None:
        self.answer = answer
        self.sources = sources or []
        self.messages: list[str] = []
        self.toolsets: list[object | None] = []
        self.attachments: list[object] = []

    async def generate(
        self,
        message: str,
        *,
        toolset: object | None = None,
        attachments: object | None = None,
    ) -> LLMResult:
        self.messages.append(message)
        self.toolsets.append(toolset)
        self.attachments.append(attachments)
        return LLMResult(text=self.answer, sources=self.sources)


class _Resolver:
    def __init__(self, resolved: str) -> None:
        self.resolved = resolved
        self.calls: list[str] = []

    async def resolve_redirect(self, url: str) -> str:
        self.calls.append(url)
        return self.resolved


class FakeChatService:
    def __init__(self, answer: str | None = None, memory_id: int | None = None) -> None:
        self.answer = answer
        self.memory_id = memory_id
        self.error: Exception | None = None
        self.calls: list[dict[str, Any]] = []

    async def reply(self, *, context: Any, message: str, uploads: list[object] | tuple[object, ...] = ()) -> ChatResult:
        if self.error is not None:
            raise self.error
        self.calls.append({"context": context, "message": message, "uploads": list(uploads)})
        return ChatResult(text=self.answer or "", memory_id=self.memory_id)


@pytest.fixture
def cog(fake_bot: SongbirdBot) -> LLMCog:
    return LLMCog(fake_bot)


def test_summary_handler_is_url_context_only(cog: LLMCog) -> None:
    assert cog.summary_handler.search_enabled is False
    assert cog.quickchat_handler.search_enabled is True


async def test_summary_splits_a_long_followup(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeSummary("x" * 2100)
    monkeypatch.setattr(cog, "summary_handler", handler)
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)

    await invoke(cog, "summary", fake_ctx, text="long text")

    send.assert_awaited()
    chunks = [call.args[0] for call in send.await_args_list]
    assert "".join(chunks) == "x" * 2100
    assert all(len(chunk) <= 2000 for chunk in chunks)
    assert isinstance(send.await_args_list[0].kwargs["allowed_mentions"], discord.AllowedMentions)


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


async def test_quickchat_with_no_answer_sends_a_fallback_error(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeQuickchat("")
    monkeypatch.setattr(cog, "quickchat_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "quickchat", fake_ctx, question="meaning")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "I couldn't come up with an answer. Try again."
    assert ctx.last_ephemeral is False


async def test_quickchat_attaches_source_buttons(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeQuickchat("42", sources=[LLMSource(url="https://example.com/page")])
    monkeypatch.setattr(cog, "quickchat_handler", handler)
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)

    await invoke(cog, "quickchat", fake_ctx, question="meaning")

    assert send.await_args is not None
    view = send.await_args.kwargs["view"]
    assert view is not None
    assert view.children[0].url == "https://example.com/page"


async def test_quickchat_resolves_grounding_redirects(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"
    resolver = _Resolver("https://example.com/real")
    monkeypatch.setattr(cog.bot.services, "link_fixer", resolver)
    handler = FakeQuickchat("42", sources=[LLMSource(url=redirect)])
    monkeypatch.setattr(cog, "quickchat_handler", handler)
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)

    await invoke(cog, "quickchat", fake_ctx, question="meaning")

    assert resolver.calls == [redirect]
    assert send.await_args is not None
    assert send.await_args.kwargs["view"].children[0].url == "https://example.com/real"


async def test_quickchat_leaves_real_source_urls_alone(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ordinary = "https://example.com/page"
    resolver = _Resolver("https://wrong.example")
    monkeypatch.setattr(cog.bot.services, "link_fixer", resolver)
    handler = FakeQuickchat("42", sources=[LLMSource(url=ordinary)])
    monkeypatch.setattr(cog, "quickchat_handler", handler)
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)

    await invoke(cog, "quickchat", fake_ctx, question="meaning")

    assert resolver.calls == []
    assert send.await_args is not None
    assert send.await_args.kwargs["view"].children[0].url == ordinary


async def test_summary_unreadable_link_sends_error(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeSummary("guess", urls_requested=True, urls_read=False)
    monkeypatch.setattr(cog, "summary_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "summary", fake_ctx, text="https://example.com")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "I could not read that link."


async def test_summary_fallback_answer_without_url_context_is_shown(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeSummary(
        "fallback answer",
        urls_requested=True,
        urls_read=False,
        url_context_attempted=False,
    )
    monkeypatch.setattr(cog, "summary_handler", handler)
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)

    await invoke(cog, "summary", fake_ctx, text="https://example.com")

    assert send.await_args is not None
    assert send.await_args.args[0] == "fallback answer"


async def test_summary_notes_partial_failures(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeSummary(
        "summary",
        urls_requested=True,
        urls_read=True,
        failed_urls=["https://bad.example"],
    )
    monkeypatch.setattr(cog, "summary_handler", handler)
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)

    await invoke(cog, "summary", fake_ctx, text="https://example.com")

    assert send.await_args is not None
    assert "Could not read: https://bad.example" in send.await_args.args[0]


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
    _set_author_names(ctx, user_id=7)
    conversation = FakeChatService("hi there", memory_id=12)
    monkeypatch.setattr(cog.bot.services, "chat", conversation)
    send = _capture_send(ctx)

    await invoke(cog, "chat", fake_ctx, message="hello")

    assert send.await_args is not None
    view = send.await_args.kwargs["view"]
    assert isinstance(view, MemoryButtonView)
    interaction = FakeInteraction(user_id=7)

    await cast(Any, view.children[0]).callback(as_interaction(interaction))

    cast(Any, cog.bot.services.memory).find.assert_awaited_once_with(12, 7)


async def test_chat_sends_the_one_time_hint(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)
    _set_author_names(ctx, user_id=7)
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
    assert "Add Songbird to your account" in send.await_args.args[0]
    update.assert_awaited_once_with(7, UpdateUserSettings(chat_hint_seen=True))


async def test_chat_hint_for_user_install_skips_the_add_app_step(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
) -> None:
    ctx = FakeCtx(user_authorised=True)
    _set_author_names(ctx, user_id=7)
    conversation = FakeChatService("hi there")
    monkeypatch.setattr(cog.bot.services, "chat", conversation)
    monkeypatch.setattr(cog.bot.services.user_settings, "get", AsyncMock(return_value=UserSettings(chat_hint_seen=False)))
    monkeypatch.setattr(
        cog.bot.services.user_settings,
        "update",
        AsyncMock(return_value=UserSettings(chat_hint_seen=True)),
    )
    send = _capture_send(ctx)

    await invoke(cog, "chat", cast(discord.ApplicationContext, ctx), message="hello")

    assert send.await_args is not None
    assert "You can change that in `/user-settings`" in send.await_args.args[0]
    assert "Add Songbird to your account" not in send.await_args.args[0]


async def test_chat_forwards_the_attachment_option(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)
    _set_author_names(ctx, user_id=7)
    conversation = FakeChatService("hi there")
    monkeypatch.setattr(cog.bot.services, "chat", conversation)
    attachment = SimpleNamespace(filename="notes.txt")

    await invoke(cog, "chat", fake_ctx, message="hello", attachment=attachment)

    assert conversation.calls[0]["uploads"] == [attachment]


async def test_quickchat_forwards_the_attachment_batch(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeQuickchat("42")
    monkeypatch.setattr(cog, "quickchat_handler", handler)
    batch = AttachmentBatch(texts=[AttachedText(filename="notes.txt", content="hello", total_chars=5)])
    loader = SimpleNamespace(load=AsyncMock(return_value=batch))
    monkeypatch.setattr(cog.bot.services, "attachments", loader)
    attachment = SimpleNamespace(filename="notes.txt")

    await invoke(cog, "quickchat", fake_ctx, question="meaning", attachment=attachment)

    loader.load.assert_awaited_once_with([attachment])
    assert handler.attachments == [batch]


async def test_summary_forwards_the_attachment_batch(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeSummary("summary")
    monkeypatch.setattr(cog, "summary_handler", handler)
    batch = AttachmentBatch(texts=[AttachedText(filename="notes.txt", content="hello", total_chars=5)])
    loader = SimpleNamespace(load=AsyncMock(return_value=batch))
    monkeypatch.setattr(cog.bot.services, "attachments", loader)
    attachment = SimpleNamespace(filename="notes.txt")

    await invoke(cog, "summary", fake_ctx, text=None, attachment=attachment)

    loader.load.assert_awaited_once_with([attachment])
    assert handler.texts == [""]
    assert handler.attachments == [batch]


async def test_chat_hint_failure_keeps_the_reply(
    monkeypatch: pytest.MonkeyPatch,
    cog: LLMCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)
    _set_author_names(ctx, user_id=7)
    conversation = FakeChatService("hi there")
    monkeypatch.setattr(cog.bot.services, "chat", conversation)
    monkeypatch.setattr(cog.bot.services.user_settings, "get", AsyncMock(return_value=UserSettings(chat_hint_seen=False)))
    monkeypatch.setattr(
        cog.bot.services.user_settings,
        "update",
        AsyncMock(side_effect=RuntimeError("db down")),
    )
    send = _capture_send(ctx)

    await invoke(cog, "chat", fake_ctx, message="hello")

    assert send.await_args_list[0].args[0] == "hi there"
    assert ctx.last_embed is None
