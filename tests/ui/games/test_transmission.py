"""Daily transmission board, keyboard, and persistent Play button."""

from datetime import date
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from discord.ui import ActionRow, Button

from songbird.db.models.games.daily import DailyRow, DailyStatus
from songbird.games.base import GameDisabled, NotAWord
from songbird.games.daily import Letter
from songbird.ui.custom_components import DeleteButton
from songbird.ui.games.transmission import DailyPlayView, TransmissionView
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, container_of

pytestmark = pytest.mark.discord

DAY = date(2026, 12, 9)


def _status(*, finished: bool = False, solved: bool = False, answer: str | None = None) -> DailyStatus:
    rows = [DailyRow(guess="CRANE", results=[Letter.GREEN] * 5)] if finished or solved else []
    return DailyStatus(
        day=DAY,
        rows=rows,
        solved=solved,
        finished=finished,
        streak=3 if solved else 0,
        max_guesses=6,
        answer=answer if finished else None,
    )


def _services(*, status: DailyStatus | None = None) -> Any:
    return SimpleNamespace(
        daily=SimpleNamespace(
            draft=MagicMock(return_value=""),
            type_letter=MagicMock(return_value="AB"),
            backspace=MagicMock(return_value=""),
            start=AsyncMock(return_value=status or _status()),
            guess=AsyncMock(return_value=status or _status()),
        )
    )


def _component_count(components: list[dict[str, Any]]) -> int:
    return sum(1 + _component_count(component.get("components", [])) for component in components)


def _key_buttons(view: TransmissionView) -> list[Button[Any]]:
    return [
        child
        for item in container_of(view).items
        if isinstance(item, ActionRow)
        for child in item.children
        if isinstance(child, Button) and not isinstance(child, DeleteButton)
    ]


async def test_keyboard_has_twenty_eight_keys_in_six_rows() -> None:
    view = TransmissionView(_status(), cast(Any, _services()), 7)

    rows = [item for item in container_of(view).items if isinstance(item, ActionRow)]
    assert len(rows) == 6
    assert len(_key_buttons(view)) == 28


async def test_board_stays_within_discords_component_cap() -> None:
    view = TransmissionView(_status(), cast(Any, _services()), 7)

    assert _component_count(view.to_components()) <= 40


async def test_custom_ids_are_scoped_to_user_and_day() -> None:
    view = TransmissionView(_status(), cast(Any, _services()), 7)

    assert button_in(view, "A").custom_id == f"daily:7:{DAY.isoformat()}:A"


async def test_letter_click_updates_the_draft() -> None:
    services = _services()
    view = TransmissionView(_status(), cast(Any, services), 7)
    interaction = FakeInteraction()

    await button_in(view, "A").callback(as_interaction(interaction))

    services.daily.type_letter.assert_called_once_with(7, DAY, "A")
    assert isinstance(interaction.response.edits[-1]["view"], TransmissionView)


async def test_enter_rejection_is_ephemeral() -> None:
    services = _services()
    services.daily.guess = AsyncMock(side_effect=NotAWord)
    view = TransmissionView(_status(), cast(Any, services), 7)
    interaction = FakeInteraction()

    await button_in(view, "Enter").callback(as_interaction(interaction))

    assert interaction.response.defer_calls
    assert interaction.followup.messages[0]["ephemeral"] is True
    assert interaction.edit_original == []


async def test_enter_submits_and_rebuilds_the_board() -> None:
    services = _services(status=_status(finished=True, solved=True, answer="CRANE"))
    view = TransmissionView(_status(), cast(Any, services), 7)
    interaction = FakeInteraction()

    await button_in(view, "Enter").callback(as_interaction(interaction))

    services.daily.guess.assert_awaited_once_with(7, "")
    assert isinstance(interaction.edit_original[-1]["view"], TransmissionView)


async def test_finished_board_disables_every_key() -> None:
    view = TransmissionView(_status(finished=True, solved=True, answer="CRANE"), cast(Any, _services()), 7)

    assert all(button.disabled for button in _key_buttons(view))


def _play_button(view: DailyPlayView) -> Button[Any]:
    button = view.children[0]
    assert isinstance(button, Button)
    return button


async def test_persistent_play_button_opens_a_private_board() -> None:
    services = _services()
    view = DailyPlayView(cast(Any, services))
    interaction = FakeInteraction()

    await _play_button(view).callback(as_interaction(interaction))

    services.daily.start.assert_awaited_once_with(7)
    assert interaction.response.defer_calls
    message = interaction.followup.messages[0]
    assert message["ephemeral"] is True
    assert isinstance(message["view"], TransmissionView)


async def test_play_button_reports_game_errors() -> None:
    services = _services()
    services.daily.start = AsyncMock(side_effect=GameDisabled)
    view = DailyPlayView(cast(Any, services))
    interaction = FakeInteraction()

    await _play_button(view).callback(as_interaction(interaction))

    message = interaction.followup.messages[0]
    assert message["ephemeral"] is True
    assert "disabled" in message["args"][0]
