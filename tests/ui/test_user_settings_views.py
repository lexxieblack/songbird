"""User settings panel: category wiring, toggles, and the data actions."""

from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest
from discord.ui import ActionRow, Section, TextDisplay

from songbird.models.user_settings import UserSettings
from songbird.services.memory import MEMORY_LIMIT
from songbird.ui.views.user_settings import UserSettingsCategory, UserSettingsView
from tests.ui.fakes import FakeInteraction, as_interaction, container_of, noop, toggle_in

pytestmark = pytest.mark.discord


def _button(view: Any, label: str) -> Any:
    buttons = [
        *[child for item in container_of(view).items if isinstance(item, ActionRow) for child in item.children],
        *[item.accessory for item in container_of(view).items if isinstance(item, Section)],
    ]
    return next(button for button in buttons if getattr(button, "label", None) == label)


def _texts(view: Any) -> list[str]:
    return [item.content for item in container_of(view).items if isinstance(item, TextDisplay)]


def _view(
    category: UserSettingsCategory = UserSettingsCategory.AI,
    memory_count: int = 0,
    **overrides: Any,
) -> UserSettingsView:
    values: dict[str, Any] = {
        "on_toggle": noop,
        "on_select_category": noop,
        "on_manage_memory": noop,
        "on_data_action": noop,
    }
    values.update(overrides)
    return UserSettingsView(UserSettings(), category, memory_count, **values)


async def test_overview_shows_the_memory_count() -> None:
    texts = _texts(_view(UserSettingsCategory.OVERVIEW, memory_count=3))

    assert "Private replies: On · Web search: On · Memory: On" in texts[0]
    assert f"-# 3 of {MEMORY_LIMIT} stored" in texts[1]


@pytest.mark.parametrize(
    ("label", "field"),
    [("Private replies", "chat_ephemeral"), ("Web search", "chat_search_enabled"), ("Memory", "memory_enabled")],
)
async def test_ai_category_wires_each_toggle_field(label: str, field: str) -> None:
    calls: list[tuple[str, bool]] = []

    async def on_toggle(_interaction: discord.Interaction, name: str, value: bool) -> None:
        calls.append((name, value))

    view = _view(on_toggle=on_toggle)

    await toggle_in(view, label).callback(as_interaction(FakeInteraction()))

    assert calls == [(field, False)]


async def test_manage_memory_button_opens_the_memory_list() -> None:
    calls: list[int] = []

    async def on_manage_memory(_interaction: discord.Interaction) -> None:
        calls.append(1)

    view = _view(memory_count=2, on_manage_memory=on_manage_memory)

    await _button(view, f"Manage memories (2 of {MEMORY_LIMIT})").callback(as_interaction(FakeInteraction()))

    assert calls == [1]


@pytest.mark.parametrize(
    ("label", "action"),
    [("Reset", "reset"), ("Delete", "delete_last"), ("Export", "export"), ("Erase", "erase")],
)
async def test_data_category_maps_each_button_to_its_action(label: str, action: str) -> None:
    calls: list[str] = []

    async def on_data_action(_interaction: discord.Interaction, name: str) -> None:
        calls.append(name)

    view = _view(UserSettingsCategory.DATA, on_data_action=on_data_action)

    await _button(view, label).callback(as_interaction(FakeInteraction()))

    assert calls == [action]


async def test_category_select_reports_the_category() -> None:
    calls: list[UserSettingsCategory] = []

    async def on_select_category(_interaction: discord.Interaction, category: UserSettingsCategory) -> None:
        calls.append(category)

    select = cast(Any, _view(on_select_category=on_select_category)).children[1].children[0]
    select._selected_values = ["data"]
    select._interaction = SimpleNamespace(data={"values": ["data"]})

    await select.callback(as_interaction(FakeInteraction()))

    assert calls == [UserSettingsCategory.DATA]
