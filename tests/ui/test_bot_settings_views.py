"""Bot settings panel and activity modal."""

from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest

from songbird.db.models.management.bot_settings import BotStatus
from songbird.ui.modals.bot_settings import ActivityModal
from songbird.ui.views.bot_settings import BotSettingsView
from tests.ui.fakes import FakeInteraction, as_interaction

pytestmark = pytest.mark.discord


def _container(view: object) -> Any:
    return cast(Any, view).children[0]


async def _noop(_interaction: discord.Interaction, _value: Any) -> None:
    return None


def _view(status: BotStatus = BotStatus.ONLINE, activity: str | None = "Hello World") -> BotSettingsView:
    return BotSettingsView(status, activity, _noop, _noop)


async def test_panel_shows_current_values() -> None:
    items = _container(_view(BotStatus.IDLE, "Listening to rain")).items[2:]

    assert items[0].content == "**Status**"
    options = items[1].children[0].options
    assert [option.value for option in options] == ["online", "idle", "dnd", "invisible"]
    assert [option.default for option in options] == [False, True, False, False]
    assert items[2].content == "**Status Message**"
    assert items[3].content == "-# Listening to rain"
    assert items[4].children[0].label == "Edit status message"


async def test_panel_shows_no_message_state() -> None:
    items = _container(_view(activity=None)).items[2:]

    assert items[3].content == "-# No status message"


async def test_status_select_reports_choice() -> None:
    calls: list[BotStatus] = []

    async def on_change(_interaction: discord.Interaction, status: BotStatus) -> None:
        calls.append(status)

    select = _container(BotSettingsView(BotStatus.ONLINE, "Hello World", on_change, _noop)).items[2:][1].children[0]
    select._selected_values = ["dnd"]
    select._interaction = SimpleNamespace(data={"values": ["dnd"]})

    await select.callback(as_interaction(FakeInteraction()))

    assert calls == [BotStatus.DND]


async def test_status_select_ignores_others() -> None:
    calls: list[BotStatus] = []

    async def on_change(_interaction: discord.Interaction, status: BotStatus) -> None:
        calls.append(status)

    select = _container(BotSettingsView(BotStatus.ONLINE, "Hello World", on_change, _noop)).items[2:][1].children[0]
    select._selected_values = ["dnd"]
    select._interaction = SimpleNamespace(data={"values": ["dnd"]})

    await select.callback(as_interaction(FakeInteraction(permitted=False)))

    assert calls == []


async def test_edit_button_opens_modal_with_current_text() -> None:
    interaction = FakeInteraction()
    button = _container(_view(activity="Current text")).items[2:][4].children[0]

    await button.callback(as_interaction(interaction))

    modal = cast(ActivityModal, interaction.response.modals[0])
    assert modal.activity.value == "Current text"


async def test_edit_button_ignores_others() -> None:
    interaction = FakeInteraction(permitted=False)
    button = _container(_view()).items[2:][4].children[0]

    await button.callback(as_interaction(interaction))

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
