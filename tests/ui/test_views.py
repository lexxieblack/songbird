"""About and translate views: structure and button wiring."""

from types import SimpleNamespace
from typing import Any, cast

import pytest
from discord.ui import ActionRow, Container, MediaGallery

from songbird import __version__
from songbird.bot import SongbirdBot
from songbird.config import Settings, SupportLink
from songbird.ui.views.about import AboutView
from songbird.ui.views.support import SupportView
from songbird.ui.views.translate import TranslateView
from tests.ui.fakes import container_of

pytestmark = pytest.mark.discord


def _bot(settings: Settings, *, user: bool = True, public: bool = True) -> SongbirdBot:
    fake = SimpleNamespace(
        user=SimpleNamespace(id=123, name="Songbird", display_avatar=SimpleNamespace(url="https://avatar")) if user else None,
        app_info=SimpleNamespace(bot_public=public),
        settings=settings,
    )
    return cast(SongbirdBot, fake)


async def test_about_view_without_user_is_empty(settings: Settings) -> None:
    view = AboutView(_bot(settings, user=False))

    assert len(view.children) == 0


async def test_about_view_builds_container_and_links(settings: Settings) -> None:
    view = AboutView(_bot(settings))

    assert len(view.children) == 1
    container = container_of(view)
    assert len(container.items) == 7  # header, separator, section, pitch, love text, separator, button row
    assert any(__version__ in getattr(item, "content", "") for item in container.items)
    button_row = cast(ActionRow[Any], container.items[6])
    labels = [cast(Any, button).label for button in button_row.children]
    assert labels == ["Add App", "Source", "Issues", "Privacy", "Terms"]
    # No source URL in the fixture, so install stays enabled but the rest are disabled.
    assert [cast(Any, button).disabled for button in button_row.children] == [False, True, True, True, True]


async def test_about_view_disables_install_for_private_bot(settings: Settings) -> None:
    view = AboutView(_bot(settings, public=False))

    button_row = cast(ActionRow[Any], container_of(view).items[6])
    assert cast(Any, button_row.children[0]).disabled is True


async def test_about_view_enables_source_links(settings: Settings) -> None:
    configured = settings.model_copy(
        update={"bot": settings.bot.model_copy(update={"source_code_url": "https://github.com/example/songbird"})}
    )

    view = AboutView(_bot(configured))

    button_row = cast(ActionRow[Any], container_of(view).items[6])
    assert [cast(Any, button).disabled for button in button_row.children] == [False, False, False, False, False]
    assert cast(Any, button_row.children[1]).url == "https://github.com/example/songbird"
    assert cast(Any, button_row.children[2]).url == "https://github.com/example/songbird/issues"


async def test_about_view_adds_support_card_when_configured(settings: Settings) -> None:
    links = [
        SupportLink(label="Ko-fi", url="https://ko-fi.com/example"),
        SupportLink(label="GitHub Sponsors", url="https://github.com/sponsors/example"),
    ]
    configured = settings.model_copy(update={"bot": settings.bot.model_copy(update={"support_links": links})})

    view = AboutView(_bot(configured))

    assert len(view.children) == 2
    support = cast(Container[Any], view.children[1])
    support_row = cast(ActionRow[Any], support.items[2])
    assert [cast(Any, button).label for button in support_row.children] == ["Ko-fi", "GitHub Sponsors"]
    assert [cast(Any, button).url for button in support_row.children] == [
        "https://ko-fi.com/example",
        "https://github.com/sponsors/example",
    ]


async def test_support_view_without_links_says_so(settings: Settings) -> None:
    view = SupportView(_bot(settings))

    items = container_of(view).items
    assert any(getattr(item, "content", "") == "-# No donation links are configured right now." for item in items)
    assert not any(isinstance(item, ActionRow) for item in items)


async def test_support_view_renders_banner_and_buttons(settings: Settings) -> None:
    configured = settings.model_copy(
        update={
            "bot": settings.bot.model_copy(
                update={
                    "support_banner_url": "https://example.com/banner.png",
                    "support_links": [SupportLink(label="Ko-fi", url="https://ko-fi.com/example")],
                }
            )
        }
    )

    view = SupportView(_bot(configured))

    container = container_of(view)
    assert any(isinstance(item, MediaGallery) for item in container.items)
    support_row = cast(ActionRow[Any], container.items[-1])
    assert cast(Any, support_row.children[0]).url == "https://ko-fi.com/example"


async def test_translate_view_shows_heading_and_text() -> None:
    view = TranslateView("English", "Spanish", "Hola")

    items = container_of(view).items
    assert items[0].items[0].content == "## English > Spanish"
    assert items[2].content == "Hola"


async def test_translate_view_has_timeout() -> None:
    view = TranslateView("a", "b", "c")

    assert view.timeout == 180


async def test_translate_view_truncates_long_text() -> None:
    view = TranslateView("English", "Spanish", "x" * 4500)

    text = container_of(view).items[2].content
    assert len(text) == 4000
    assert text.endswith("...")
