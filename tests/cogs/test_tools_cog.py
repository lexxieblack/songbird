"""Tools cog: translate/file/wolfram/convert/fix/ping behaviour and ban gating."""

import inspect
from datetime import date
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from discord import File
from discord.commands import AutocompleteContext
from discord.ext import commands

from songbird.bot import SongbirdBot
from songbird.cogs.tools import ToolsCog
from songbird.commands.tools.currency import CurrencyHandler
from songbird.models.currency import ConversionResult, Currency, CurrencyError
from songbird.models.exception import GifError, SearchError
from songbird.models.image_translation import ImageTranslationError, ImageTranslationResult
from songbird.models.translation import TranslationError
from songbird.services.search import SearchResult
from songbird.ui.modals.file import FileModal
from songbird.ui.modals.translate import TranslateMessageModal, TranslateModal
from songbird.ui.views.sources import SourceLinksView
from songbird.ui.views.translate import TranslateView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx, make_message

pytestmark = pytest.mark.discord

COMMANDS: list[tuple[str, dict[str, Any]]] = [
    ("translate", {"text": "hello"}),
    ("translate", {"text": None}),
    ("translate_message", {"message": make_message()}),
    ("file", {}),
    ("wolfram", {"query": "2+2"}),
    ("convert", {"amount": 1.0, "from_": "USD", "to_": "EUR"}),
    ("fix", {"link": "https://example.com"}),
    ("ping", {}),
]


def _fake(ctx: discord.ApplicationContext) -> FakeCtx:
    return cast(FakeCtx, ctx)


def _services(bot: SongbirdBot) -> Any:
    return cast(Any, bot.services)


def _capture_send(ctx: FakeCtx) -> AsyncMock:
    # `followup.send` is called positionally by `/fix`; the shared fake only takes kwargs.
    send = AsyncMock()
    setattr(ctx.followup, "send", send)  # noqa: B010 - mypy forbids assigning a method
    return send


class FakeTranslate:
    def __init__(self, result: tuple[str, str, str] = ("English", "German", "Hallo")) -> None:
        self.result = result
        self.error: Exception | None = None
        self.calls: list[dict[str, Any]] = []

    async def translate_with_meta(
        self,
        text: str,
        target_lang: str,
        source_lang: str | None = None,
    ) -> tuple[str, str, str]:
        if self.error is not None:
            raise self.error
        self.calls.append({"text": text, "target_lang": target_lang, "source_lang": source_lang})
        return self.result


class FakeImageTranslate:
    def __init__(self, result: ImageTranslationResult | None = None) -> None:
        self.result = result or ImageTranslationResult(image=b"png-bytes", source_name="English", target_name="German")
        self.error: Exception | None = None
        self.calls: list[dict[str, Any]] = []

    async def translate_image_with_meta(
        self,
        data: bytes,
        target_lang: str,
        source_lang: str | None = None,
    ) -> ImageTranslationResult:
        if self.error is not None:
            raise self.error
        self.calls.append({"data": data, "target_lang": target_lang, "source_lang": source_lang})
        return self.result


class FakeWolfram:
    def __init__(self, result: File | None) -> None:
        self.result = result
        self.error: Exception | None = None
        self.queries: list[str] = []

    async def query(self, query: str) -> File | None:
        if self.error is not None:
            raise self.error
        self.queries.append(query)
        return self.result


class FakeFix:
    def __init__(self, result: list[str]) -> None:
        self.result = result
        self.error: Exception | None = None
        self.links: list[str] = []

    async def fix(self, link: str) -> list[str]:
        if self.error is not None:
            raise self.error
        self.links.append(link)
        return self.result


class FakeGif:
    def __init__(self) -> None:
        self.error: Exception | None = None
        self.links: list[tuple[str, int, int, int]] = []
        self.files: list[tuple[bytes, int, int, int]] = []
        self.images: list[tuple[bytes, int]] = []

    async def from_link(self, link: str, start: int, duration: int, max_bytes: int) -> bytes:
        if self.error is not None:
            raise self.error
        self.links.append((link, start, duration, max_bytes))
        return b"GIF89a"

    async def from_bytes(self, data: bytes, start: int, duration: int, max_bytes: int) -> bytes:
        if self.error is not None:
            raise self.error
        self.files.append((data, start, duration, max_bytes))
        return b"GIF89a"

    async def from_image(self, data: bytes, max_bytes: int) -> bytes:
        if self.error is not None:
            raise self.error
        self.images.append((data, max_bytes))
        return b"GIF89a"


class FakeCurrencyService:
    def __init__(self, result: ConversionResult | None = None) -> None:
        self.result = result
        self.error: Exception | None = None
        self.calls: list[tuple[Decimal, str, str]] = []
        self.currencies: list[Currency] = []

    async def convert(self, amount: Decimal, base: str, quote: str) -> ConversionResult:
        if self.error is not None:
            raise self.error
        self.calls.append((amount, base, quote))
        assert self.result is not None
        return self.result

    async def list_currencies(self) -> list[Currency]:
        if self.error is not None:
            raise self.error
        return self.currencies


def _conversion() -> ConversionResult:
    return ConversionResult(
        amount=Decimal("10"),
        converted=Decimal("9.1"),
        rate=Decimal("0.91"),
        rate_date=date(2024, 1, 2),
        base="USD",
        quote="EUR",
    )


@pytest.fixture
def cog(fake_bot: SongbirdBot) -> ToolsCog:
    return ToolsCog(fake_bot)


def test_translate_slash_defaults_to_auto_source_and_english_target() -> None:
    params = inspect.signature(ToolsCog.translate.callback).parameters

    assert params["to_lang"].default.default == "english"
    assert params["from_lang"].default.default == "auto"


async def test_translate_without_text_opens_modal(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate", fake_ctx, text=None, to_lang="en", from_lang=None)

    assert ctx.defer_calls == []
    method, kwargs = ctx.response.calls[0]
    assert method == "send_modal"
    assert isinstance(kwargs["modal"], TranslateModal)


async def test_translate_sends_result_view(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeTranslate()
    monkeypatch.setattr(cog, "translate_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate", fake_ctx, text="hello", to_lang="de", from_lang=None)

    assert ctx.defer_calls == [{}]
    assert handler.calls == [{"text": "hello", "target_lang": "de", "source_lang": None}]
    method, kwargs = ctx.followup.calls[0]
    assert method == "send"
    assert isinstance(kwargs["view"], TranslateView)
    assert isinstance(kwargs["allowed_mentions"], discord.AllowedMentions)


async def test_translate_failure_sends_error(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeTranslate()
    handler.error = RuntimeError("boom")
    monkeypatch.setattr(cog, "translate_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate", fake_ctx, text="hello", to_lang="de", from_lang="en")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Translation failed."


async def test_translate_with_image_sends_the_translated_image(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeImageTranslate()
    monkeypatch.setattr(cog, "translate_handler", handler)
    ctx = _fake(fake_ctx)
    attachment = _attachment()

    await invoke(cog, "translate", fake_ctx, image=attachment, to_lang="de", from_lang=None)

    assert ctx.defer_calls == [{}]
    assert handler.calls == [{"data": b"png", "target_lang": "de", "source_lang": None}]
    method, kwargs = ctx.followup.calls[0]
    assert method == "send"
    assert kwargs["content"] == "**English > German**"
    assert isinstance(kwargs["file"], File)
    assert isinstance(kwargs["allowed_mentions"], discord.AllowedMentions)


async def test_translate_with_image_reports_image_errors(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeImageTranslate()
    handler.error = ImageTranslationError("I could not find any text in that image.")
    monkeypatch.setattr(cog, "translate_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate", fake_ctx, image=_attachment(), to_lang="de", from_lang=None)

    assert ctx.defer_calls == [{}]
    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "I could not find any text in that image."
    assert ctx.followup.calls == []


async def test_translate_rejects_text_and_an_image_together(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeImageTranslate()
    monkeypatch.setattr(cog, "translate_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate", fake_ctx, text="hello", image=_attachment(), to_lang="de", from_lang=None)

    assert handler.calls == []
    assert ctx.defer_calls == []
    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Give me either text or an uploaded image, not both."


async def test_translate_rejects_a_non_image_attachment(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeImageTranslate()
    monkeypatch.setattr(cog, "translate_handler", handler)
    ctx = _fake(fake_ctx)

    attachment = _attachment(content_type="text/plain", filename="notes.txt")
    await invoke(cog, "translate", fake_ctx, image=attachment, to_lang="de", from_lang=None)

    assert handler.calls == []
    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "That attachment isn't an image."


async def test_translate_with_image_is_rate_limited(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeImageTranslate()
    monkeypatch.setattr(cog, "translate_handler", handler)
    ctx = _fake(fake_ctx)
    cast(Any, ctx.author).id = 42

    await invoke(cog, "translate", fake_ctx, image=_attachment(), to_lang="de", from_lang=None)
    second = FakeCtx()
    cast(Any, second.author).id = 42

    with pytest.raises(commands.CommandOnCooldown):
        await invoke(cog, "translate", cast(Any, second), image=_attachment(), to_lang="de", from_lang=None)


async def test_translate_message_opens_the_message_modal(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate_message", fake_ctx, message=make_message())

    assert isinstance(ctx.sent_modals[0], TranslateMessageModal)


async def test_file_opens_the_file_modal(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "file", fake_ctx)

    assert isinstance(ctx.sent_modals[0], FileModal)


async def test_translate_shows_the_translation_error_message(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeTranslate()
    handler.error = TranslationError("Unsupported target language.")
    monkeypatch.setattr(cog, "translate_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate", fake_ctx, text="hello", to_lang="xx", from_lang=None)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Unsupported target language."


async def test_wolfram_rejects_empty_query(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "wolfram", fake_ctx, query="")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Please provide a query for Wolfram Alpha."


async def test_wolfram_sends_file(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    gif = File(fp=BytesIO(b"gif"), filename="wolfram.gif")
    handler = FakeWolfram(gif)
    monkeypatch.setattr(cog, "wolfram_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "wolfram", fake_ctx, query="2+2")

    assert ctx.defer_calls == [{}]
    assert handler.queries == ["2+2"]
    assert ctx.followup.calls[0][1]["file"] is gif
    assert ctx.followup.calls[0][1]["embed"].image.url == "attachment://wolfram.gif"
    assert ctx.followup.calls[0][1]["allowed_mentions"].everyone is False


async def test_wolfram_failure_sends_error(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeWolfram(None)
    monkeypatch.setattr(cog, "wolfram_handler", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "wolfram", fake_ctx, query="2+2")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Wolfram query failed."


async def test_convert_sends_formatted_embed(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeCurrencyService(_conversion())
    monkeypatch.setattr(cog, "currency_handler", CurrencyHandler(cast(Any, service)))
    ctx = _fake(fake_ctx)

    await invoke(cog, "convert", fake_ctx, amount=10.0, from_="usd", to_="eur")

    assert ctx.defer_calls == [{}]
    assert service.calls == [(Decimal("10.0"), "usd", "eur")]
    embed = ctx.followup.calls[0][1]["embed"]
    assert embed.title == "Currency Conversion"
    assert embed.description.startswith("**10 USD = 9.1 EUR**")


async def test_convert_reports_a_failed_send(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeCurrencyService(_conversion())
    monkeypatch.setattr(cog, "currency_handler", CurrencyHandler(cast(Any, service)))
    ctx = _fake(fake_ctx)
    send = _capture_send(ctx)
    response = cast(Any, SimpleNamespace(status=400, reason="Bad Request"))
    send.side_effect = discord.HTTPException(response=response, message="too large")

    await invoke(cog, "convert", fake_ctx, amount=1.0, from_="usd", to_="eur")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "I couldn't send the conversion. Please try again."


async def test_convert_rejects_zero_amount(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "convert", fake_ctx, amount=0.0, from_="usd", to_="eur")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Amount must be greater than zero."


async def test_convert_reports_service_error(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeCurrencyService(_conversion())
    service.error = CurrencyError("Unknown currency code: XXX")
    monkeypatch.setattr(cog, "currency_handler", CurrencyHandler(cast(Any, service)))
    ctx = _fake(fake_ctx)

    await invoke(cog, "convert", fake_ctx, amount=1.0, from_="usd", to_="xxx")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Unknown currency code: XXX"


async def test_fix_sends_formatted_links(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeFix(["https://example.com/a", "https://example.com/b"])
    monkeypatch.setattr(cog.services, "link_fixer", handler)

    def extract(_url: str) -> SimpleNamespace:
        return SimpleNamespace(domain="example", suffix="com")

    monkeypatch.setattr("songbird.utils.urls._EXTRACT", extract)
    send = _capture_send(_fake(fake_ctx))

    await invoke(cog, "fix", fake_ctx, link="https://example.com/a")

    assert handler.links == ["https://example.com/a"]
    assert send.await_count == 1
    assert send.await_args is not None
    assert send.await_args.args[0] == ("[example.com](https://example.com/a)\n[example.com](https://example.com/b)")


async def test_fix_rejects_empty_link(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "fix", fake_ctx, link="")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Please provide a link to fix."


async def test_fix_rejects_non_url(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeFix([])
    monkeypatch.setattr(cog.services, "link_fixer", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "fix", fake_ctx, link="not a link")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Please provide a valid http(s) link."
    assert handler.links == []
    assert ctx.defer_calls == []


async def test_fix_reports_a_failure(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    handler = FakeFix([])
    handler.error = RuntimeError("boom")
    monkeypatch.setattr(cog.services, "link_fixer", handler)
    ctx = _fake(fake_ctx)

    await invoke(cog, "fix", fake_ctx, link="https://example.com/a")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Link fixing failed."


async def test_ping_reports_latency(cog: ToolsCog, fake_bot: SongbirdBot, fake_ctx: discord.ApplicationContext) -> None:
    cast(Any, fake_bot).latency = 0.123
    ctx = _fake(fake_ctx)

    await invoke(cog, "ping", fake_ctx)

    assert ctx.respond_calls[0]["args"] == (":satellite: `123`ms",)


async def test_currency_autocomplete_filters_currencies(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
) -> None:
    service = FakeCurrencyService()
    service.currencies = [Currency(iso_code="USD", name="United States Dollar"), Currency(iso_code="EUR", name="Euro")]
    monkeypatch.setattr(cog, "currency_handler", CurrencyHandler(cast(Any, service)))

    choices = await cog.currency_autocomplete(cast(AutocompleteContext, SimpleNamespace(value="eu")))

    assert [choice.value for choice in choices] == ["EUR"]


async def test_currency_autocomplete_swallows_errors(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
) -> None:
    handler = SimpleNamespace(autocomplete=AsyncMock(side_effect=RuntimeError("down")))
    monkeypatch.setattr(cog, "currency_handler", handler)

    assert await cog.currency_autocomplete(cast(AutocompleteContext, SimpleNamespace(value="usd"))) == []


def _attachment(content_type: str = "image/png", filename: str = "image.png") -> discord.Attachment:
    # MagicMock(spec=...) passes isinstance checks, so the cog sees a real Attachment.
    return cast(
        discord.Attachment,
        MagicMock(
            spec=discord.Attachment,
            read=AsyncMock(return_value=b"png"),
            size=3,
            content_type=content_type,
            filename=filename,
        ),
    )


async def test_image_translation_is_rate_limited(
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    message = make_message(attachments=[_attachment()])
    ctx = _fake(fake_ctx)
    cast(Any, ctx.author).id = 42

    await invoke(cog, "translate_message", fake_ctx, message=message)
    assert isinstance(ctx.sent_modals[0], TranslateMessageModal)

    second = FakeCtx()
    cast(Any, second.author).id = 42
    with pytest.raises(commands.CommandOnCooldown):
        await invoke(cog, "translate_message", cast(Any, second), message=message)


async def test_translate_message_with_an_image_opens_the_image_modal(
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    attachment = _attachment()
    message = make_message(attachments=[attachment])
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate_message", fake_ctx, message=message)

    modal = ctx.sent_modals[0]
    assert isinstance(modal, TranslateMessageModal)
    assert modal.attachment is attachment
    assert modal.image_url is None
    assert modal.title == "Translate Image"


async def test_translate_message_with_a_linked_image_uses_the_discord_proxy(
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    proxy = "https://media.discordapp.net/attachments/1/2/screenshot.png"
    message = make_message(content=proxy, embeds=[SimpleNamespace(image=SimpleNamespace(proxy_url=proxy), thumbnail=None)])
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate_message", fake_ctx, message=message)

    modal = ctx.sent_modals[0]
    assert isinstance(modal, TranslateMessageModal)
    assert modal.attachment is None
    assert modal.image_url == proxy
    assert modal.title == "Translate Image"


async def test_translate_message_with_text_and_a_link_preview_keeps_the_text(
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    proxy = "https://media.discordapp.net/attachments/1/2/screenshot.png"
    message = make_message(
        content="look at this https://example.com/article",
        embeds=[SimpleNamespace(image=SimpleNamespace(proxy_url=proxy), thumbnail=None)],
    )
    ctx = _fake(fake_ctx)

    await invoke(cog, "translate_message", fake_ctx, message=message)

    modal = ctx.sent_modals[0]
    assert isinstance(modal, TranslateMessageModal)
    assert modal.image_url is None
    assert modal.title == "Translate Text"


def _video_attachment(
    content_type: str = "video/mp4",
    filename: str = "clip.mp4",
    size: int = 4,
) -> discord.Attachment:
    return cast(
        discord.Attachment,
        MagicMock(
            spec=discord.Attachment,
            content_type=content_type,
            filename=filename,
            size=size,
            read=AsyncMock(return_value=b"video"),
        ),
    )


def _with_filesize_limit(ctx: FakeCtx, limit: int = 25 * 1024 * 1024) -> None:
    cast(Any, ctx.guild).filesize_limit = limit


@pytest.mark.parametrize(
    "kwargs",
    [
        {"link": None, "video": None},
        {"link": "https://x.com/user/status/1", "video": _video_attachment()},
    ],
    ids=["neither", "both"],
)
async def test_gif_requires_exactly_one_source(
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
    kwargs: dict[str, Any],
) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "gif", fake_ctx, start=0, duration=None, **kwargs)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Give me either a link or an uploaded file, not both."
    assert ctx.defer_calls == []


async def test_gif_rejects_a_duration_over_the_limit(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "gif", fake_ctx, link="https://x.com/user/status/1", video=None, start=0, duration=31)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "A GIF can be at most 30 seconds."
    assert ctx.defer_calls == []


async def test_gif_sends_a_link_as_an_inline_gif(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeGif()
    monkeypatch.setattr(cog.services, "gif", service)
    ctx = _fake(fake_ctx)
    _with_filesize_limit(ctx)

    await invoke(cog, "gif", fake_ctx, link="https://x.com/user/status/1", video=None, start=2, duration=None)

    assert ctx.defer_calls == [{}]
    assert service.links == [("https://x.com/user/status/1", 2, 15, cog.settings.gif.max_output_bytes)]
    method, kwargs = ctx.followup.calls[0]
    assert method == "send"
    assert kwargs["file"].filename == "songbird.gif"
    assert kwargs["embed"].image.url == "attachment://songbird.gif"
    assert kwargs["allowed_mentions"].everyone is False


async def test_gif_reports_a_failed_send(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeGif()
    monkeypatch.setattr(cog.services, "gif", service)
    ctx = _fake(fake_ctx)
    _with_filesize_limit(ctx)
    send = _capture_send(ctx)
    response = cast(Any, SimpleNamespace(status=413, reason="Payload Too Large"))
    send.side_effect = discord.HTTPException(response=response, message="too large")

    await invoke(cog, "gif", fake_ctx, link="https://x.com/user/status/1", video=None, start=0, duration=None)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "I couldn't send the GIF. Please try again."


async def test_gif_converts_an_uploaded_attachment(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeGif()
    monkeypatch.setattr(cog.services, "gif", service)
    ctx = _fake(fake_ctx)
    _with_filesize_limit(ctx)

    await invoke(cog, "gif", fake_ctx, link=None, video=_video_attachment(), start=0, duration=5)

    assert service.files == [(b"video", 0, 5, cog.settings.gif.max_output_bytes)]
    assert ctx.followup.calls[0][1]["file"].filename == "songbird.gif"


async def test_gif_converts_an_uploaded_image_to_a_one_frame_gif(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeGif()
    monkeypatch.setattr(cog.services, "gif", service)
    ctx = _fake(fake_ctx)
    _with_filesize_limit(ctx)

    await invoke(
        cog,
        "gif",
        fake_ctx,
        link=None,
        video=_video_attachment(content_type="image/png", filename="screenshot.png"),
        start=3,
        duration=30,
    )

    assert service.images == [(b"video", cog.settings.gif.max_output_bytes)]
    assert service.files == []
    assert ctx.followup.calls[0][1]["file"].filename == "songbird.gif"


async def test_gif_rejects_an_unsupported_attachment(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(
        cog,
        "gif",
        fake_ctx,
        link=None,
        video=_video_attachment(content_type="application/pdf", filename="notes.pdf"),
        start=0,
        duration=None,
    )

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "That attachment isn't a video or an image."
    assert ctx.defer_calls == []


async def test_gif_reports_a_conversion_error(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeGif()
    service.error = GifError("That video is larger than the limit.")
    monkeypatch.setattr(cog.services, "gif", service)
    ctx = _fake(fake_ctx)
    _with_filesize_limit(ctx)

    await invoke(cog, "gif", fake_ctx, link="https://x.com/user/status/1", video=None, start=0, duration=None)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "That video is larger than the limit."
    assert ctx.followup.calls == []


async def test_gif_rejects_an_oversized_upload(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)
    video = _video_attachment(size=cog.settings.gif.max_source_bytes + 1)

    await invoke(cog, "gif", fake_ctx, link=None, video=video, start=0, duration=None)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "That video is larger than the limit."
    assert ctx.defer_calls == []


async def test_gif_is_rate_limited(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    monkeypatch.setattr(cog.services, "gif", FakeGif())
    first = _fake(fake_ctx)
    cast(Any, first.author).id = 42
    _with_filesize_limit(first)

    await invoke(cog, "gif", fake_ctx, link="https://x.com/user/status/1", video=None, start=0, duration=None)

    second = FakeCtx()
    cast(Any, second.author).id = 42
    with pytest.raises(commands.CommandOnCooldown):
        await invoke(cog, "gif", cast(Any, second), link="https://x.com/user/status/1", video=None, start=0, duration=None)


class FakeSearch:
    def __init__(self, results: list[SearchResult] | None = None) -> None:
        self.results = results or []
        self.error: Exception | None = None
        self.calls: list[tuple[str, str | None]] = []

    async def search(self, query: str, *, site: str | None = None) -> list[SearchResult]:
        if self.error is not None:
            raise self.error
        self.calls.append((query, site))
        return self.results


def _search_results() -> list[SearchResult]:
    return [
        SearchResult(title="Jaina Proudmoore", url="https://www.wowhead.com/jaina", description="A page about Jaina."),
        SearchResult(title="Jaina - WoW", url="https://www.wowhead.com/npc=1", description="NPC entry."),
        SearchResult(title="Jaina lore", url="https://warcraft.wiki.gg/jaina", description="Wiki page."),
    ]


async def test_search_shows_the_top_result_and_buttons_for_the_rest(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeSearch(_search_results())
    monkeypatch.setattr(cog.services, "search", service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "search", fake_ctx, query="wowhead jaina proudmoore", site=None)

    assert ctx.defer_calls == [{}]
    assert service.calls == [("wowhead jaina proudmoore", None)]
    content = ctx.followup.calls[0][1]["content"]
    assert content == "**Jaina Proudmoore**\nA page about Jaina.\n<https://www.wowhead.com/jaina>"
    view = ctx.followup.calls[0][1]["view"]
    assert isinstance(view, SourceLinksView)
    assert len(view.children) == 2
    assert ctx.followup.calls[0][1]["allowed_mentions"].everyone is False


async def test_search_sends_one_result_without_a_view(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    monkeypatch.setattr(cog.services, "search", FakeSearch(_search_results()[:1]))
    ctx = _fake(fake_ctx)

    await invoke(cog, "search", fake_ctx, query="jaina", site=None)

    assert "view" not in ctx.followup.calls[0][1]


async def test_search_reports_no_results(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    monkeypatch.setattr(cog.services, "search", FakeSearch())
    ctx = _fake(fake_ctx)

    await invoke(cog, "search", fake_ctx, query="jaina", site=None)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "No results for that query."


async def test_search_reports_no_results_on_the_requested_site(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    monkeypatch.setattr(cog.services, "search", FakeSearch())
    ctx = _fake(fake_ctx)

    await invoke(cog, "search", fake_ctx, query="jaina", site="https://www.wowhead.com")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "No results on wowhead.com."


async def test_search_reports_an_unavailable_service(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = FakeSearch()
    service.error = SearchError("Brave returned 429")
    monkeypatch.setattr(cog.services, "search", service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "search", fake_ctx, query="jaina", site=None)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Search is unavailable right now."


async def test_search_rejects_an_empty_query(cog: ToolsCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "search", fake_ctx, query="   ", site=None)

    assert ctx.defer_calls == []
    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Please provide something to search for."


async def test_search_is_on_cooldown_per_user(
    monkeypatch: pytest.MonkeyPatch,
    cog: ToolsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    monkeypatch.setattr(cog.services, "search", FakeSearch(_search_results()))
    ctx = _fake(fake_ctx)

    await invoke(cog, "search", fake_ctx, query="jaina", site=None)

    with pytest.raises(commands.CommandOnCooldown):
        await invoke(cog, "search", fake_ctx, query="jaina", site=None)

    assert len(ctx.defer_calls) == 1
