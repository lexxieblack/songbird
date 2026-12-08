"""Bot settings panel and activity modal."""

from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest
from discord.ui import ActionRow, Select

from songbird.db.models.management.bot_settings import BotStatus
from songbird.ui.modals.bot_settings import ActivityModal
from songbird.ui.views.bot_settings import BotSettingsView
from tests.ui.fakes import FakeInteraction, as_interaction, container_of, noop

pytestmark = pytest.mark.discord


def _status_select(view: BotSettingsView) -> Any:
    return next(
        item.children[0]
        for item in container_of(view).items
        if isinstance(item, ActionRow) and isinstance(item.children[0], Select)
    )


def _edit_button(view: BotSettingsView) -> Any:
    return next(
        item.children[0]
        for item in container_of(view).items
        if isinstance(item, ActionRow) and getattr(item.children[0], "label", None) == "Edit status message"
    )


def _content(view: BotSettingsView) -> list[str]:
    return [getattr(item, "content", "") for item in container_of(view).items]


def _view(status: BotStatus = BotStatus.ONLINE, activity: str | None = "Hello World") -> BotSettingsView:
    return BotSettingsView(status, activity, noop, noop)


async def test_panel_shows_current_values() -> None:
    view = _view(BotStatus.IDLE, "Listening to rain")

    assert "**Status**" in _content(view)
    assert [option.value for option in _status_select(view).options] == ["online", "idle", "dnd", "invisible"]
    assert [option.default for option in _status_select(view).options] == [False, True, False, False]
    assert "**Status Message**" in _content(view)
    assert "-# Listening to rain" in _content(view)
    assert _edit_button(view).label == "Edit status message"


async def test_panel_shows_no_message_state() -> None:
    assert "-# No status message" in _content(_view(activity=None))


@pytest.mark.parametrize("permitted", [True, False])
async def test_status_select_reports_choice(permitted: bool) -> None:
    calls: list[BotStatus] = []

    async def on_change(_interaction: discord.Interaction, status: BotStatus) -> None:
        calls.append(status)

    select = _status_select(BotSettingsView(BotStatus.ONLINE, "Hello World", on_change, noop))
    select._selected_values = ["dnd"]
    select._interaction = SimpleNamespace(data={"values": ["dnd"]})

    await select.callback(as_interaction(FakeInteraction(permitted=permitted)))

    assert calls == ([BotStatus.DND] if permitted else [])


async def test_edit_button_opens_modal_with_current_text() -> None:
    interaction = FakeInteraction()

    await _edit_button(_view(activity="Current text")).callback(as_interaction(interaction))

    modal = cast(ActivityModal, interaction.response.modals[0])
    assert modal.activity.value == "Current text"


async def test_edit_button_ignores_others() -> None:
    interaction = FakeInteraction(permitted=False)

    await _edit_button(_view()).callback(as_interaction(interaction))

    assert interaction.response.modals == []


async def test_activity_modal_submits_trimmed_text() -> None:
    submitted: list[str | None] = []

    async def on_submit(_interaction: discord.Interaction, activity: str | None) -> None:
        submitted.append(activity)

    modal = ActivityModal("Old", on_submit)
    modal.activity.value = "  New  "
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert submitted == ["New"]
    assert interaction.response.messages == []


async def test_activity_modal_submits_none_when_blank() -> None:
    submitted: list[str | None] = []

    async def on_submit(_interaction: discord.Interaction, activity: str | None) -> None:
        submitted.append(activity)

    modal = ActivityModal("Old", on_submit)
    modal.activity.value = "   "
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert submitted == [None]
    assert interaction.response.messages == []
