"""Server settings panel rendering and component callbacks."""

from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest

from songbird.models.server_settings import AISettings, LoggingSettings, ServerSettings
from songbird.ui.views.server_settings import ServerSettingsView, SettingsCategory
from tests.ui.fakes import FakeInteraction, as_interaction

pytestmark = pytest.mark.discord


def _container(view: object) -> Any:
    return cast(Any, view).children[0]


async def _noop(*_args: Any) -> None:
    return None


def _view(
    settings: ServerSettings | None = None,
    category: SettingsCategory = SettingsCategory.AI,
    **overrides: Any,
) -> ServerSettingsView:
    values: dict[str, Any] = {
        "guild_name": "Test Guild",
        "on_change_ai": _noop,
        "on_change_log_channel": _noop,
        "on_select_category": _noop,
    }
    values.update(overrides)
    return ServerSettingsView(settings or ServerSettings(), category, **values)


async def test_ai_category_shows_both_toggles_on_by_default() -> None:
    items = _container(_view()).items[2:]

    assert items[0].content == "**AI chat**"
    assert items[1].items[0].content.startswith("**Mentions**")
    assert items[1].accessory.label == "On"
    assert items[1].accessory.style is discord.ButtonStyle.success
    assert items[2].items[0].content.startswith("**Replies**")
    assert items[2].accessory.label == "On"


async def test_ai_category_shows_off_state() -> None:
    settings = ServerSettings(ai=AISettings(mention_enabled=False, reply_enabled=False))
    items = _container(_view(settings)).items[2:]

    assert items[1].accessory.label == "Off"
    assert items[1].accessory.style is discord.ButtonStyle.danger


async def test_moderation_category_shows_three_channel_pickers() -> None:
    settings = ServerSettings(
        logging=LoggingSettings(
            member_log_channel_id=1,
            message_log_channel_id=2,
            voice_log_channel_id=None,
        )
    )
    items = _container(_view(settings, SettingsCategory.MODERATION)).items[2:]

    defaults = [
        item.children[0].default_values[0].id if item.children[0].default_values else None
        for item in items
        if type(item).__name__ == "ActionRow" and item.children
    ]
    assert defaults == [1, 2, None]


async def test_category_select_lists_all_categories() -> None:
    select = cast(Any, _view().children[1]).children[0]

    assert [option.value for option in select.options] == ["overview", "ai", "moderation"]
    assert [option.default for option in select.options] == [False, True, False]


async def test_overview_shows_current_state() -> None:
    settings = ServerSettings(
        ai=AISettings(mention_enabled=True, reply_enabled=False),
        logging=LoggingSettings(
            member_log_channel_id=1,
            message_log_channel_id=2,
            voice_log_channel_id=None,
        ),
    )
    items = _container(_view(settings, SettingsCategory.OVERVIEW)).items[2:]

    assert "Mentions: On" in items[0].content
    assert "Replies: Off" in items[0].content
    assert "Member: <#1>" in items[1].content
    assert "Messages: <#2>" in items[1].content
    assert "Voice: Not set" in items[1].content


async def test_toggle_button_reports_the_inverse() -> None:
    calls: list[tuple[str, bool]] = []

    async def on_change_ai(_interaction: discord.Interaction, field: str, value: bool) -> None:
        calls.append((field, value))

    items = _container(_view(on_change_ai=on_change_ai)).items[2:]
    button = items[1].accessory

    await button.callback(as_interaction(FakeInteraction()))

    assert calls == [("mention_enabled", False)]


async def test_toggle_button_ignores_other_users() -> None:
    calls: list[tuple[str, bool]] = []

    async def on_change_ai(_interaction: discord.Interaction, field: str, value: bool) -> None:
        calls.append((field, value))

    items = _container(_view(on_change_ai=on_change_ai)).items[2:]
    button = items[1].accessory

    await button.callback(as_interaction(FakeInteraction(permitted=False)))

    assert calls == []


async def test_channel_select_reports_the_channel() -> None:
    calls: list[tuple[str, int | None]] = []

    async def on_change_log_channel(_interaction: discord.Interaction, field: str, channel_id: int | None) -> None:
        calls.append((field, channel_id))

    items = _container(_view(category=SettingsCategory.MODERATION, on_change_log_channel=on_change_log_channel)).items[2:]
    select = items[1].children[0]

    await select._on_change(as_interaction(FakeInteraction()), 99)

    assert calls == [("member_log_channel_id", 99)]


async def test_category_select_reports_the_category() -> None:
    calls: list[SettingsCategory] = []

    async def on_select_category(_interaction: discord.Interaction, category: SettingsCategory) -> None:
        calls.append(category)

    select = cast(Any, _view(on_select_category=on_select_category).children[1]).children[0]
    select._selected_values = ["moderation"]
    select._interaction = SimpleNamespace(data={"values": ["moderation"]})

    await select.callback(as_interaction(FakeInteraction()))

    assert calls == [SettingsCategory.MODERATION]
