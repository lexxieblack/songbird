"""Hangman board buttons, disabled states, and the replay path."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from discord import ButtonStyle
from discord.ui import ActionRow, Button

from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus, Outcome
from songbird.games.base import NotPlaying
from songbird.games.hangman import ALPHABET, HangmanEngine, HangmanState
from songbird.ui.games.hangman import HangmanView
from tests.ui.fakes import FakeInteraction, as_interaction, container_of

pytestmark = pytest.mark.discord

ENGINE = HangmanEngine(["planet", "silver", "garden"])


def _state(word: str = "planet", **overrides: Any) -> HangmanState:
    return HangmanState(word=word, **overrides)


def _snapshot(state: HangmanState, *, status: GameStatus = GameStatus.ACTIVE) -> GameSnapshot:
    now = datetime.now(UTC)
    game = Game(
        game_id=uuid4(),
        kind="hangman",
        guild_id=1,
        channel_id=1000,
        message_id=100,
        host_id=7,
        invitee_id=None,
        capacity=1,
        bet=0,
        status=status,
        state=state.model_dump(mode="json"),
        state_version=1,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(minutes=60),
    )
    player = GamePlayer(
        game_id=game.game_id,
        user_id=7,
        seat=0,
        outcome=Outcome.WIN if status is GameStatus.FINISHED and state.lives > 0 else None,
        stake=0,
        rating_before=None,
        rating_after=None,
    )
    return GameSnapshot(game=game, players=[player])


def _services(state: HangmanState, snapshot: GameSnapshot) -> Any:
    return SimpleNamespace(
        game=SimpleNamespace(
            engine=lambda _kind: ENGINE,
            meta=lambda _kind: ENGINE.meta,
            state=lambda _game: state,
            play=AsyncMock(return_value=snapshot),
            get=AsyncMock(return_value=snapshot),
            create_lobby=AsyncMock(return_value=snapshot),
            start=AsyncMock(return_value=snapshot),
            attach_board=AsyncMock(return_value=snapshot),
        ),
    )


def _board(snapshot: GameSnapshot, state: HangmanState) -> tuple[HangmanView, Any]:
    services = _services(state, snapshot)
    return HangmanView(snapshot, cast(Any, services)), services


def _button(view: object, action: str) -> Any:
    for item in container_of(view).items:
        if not isinstance(item, ActionRow):
            continue
        for child in item.children:
            if isinstance(child, Button) and (child.custom_id or "").endswith(action):
                return child
    raise AssertionError(f"No button for {action!r}")


async def test_every_letter_gets_a_button_with_the_game_id() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, _ = _board(snapshot, state)

    for letter in ALPHABET:
        assert _button(view, f"guess:{letter}").custom_id == f"game:{snapshot.game.game_id}:guess:{letter}"


async def test_guessed_letters_are_disabled_and_coloured() -> None:
    state = _state(guessed=["p", "x"], lives=5)
    snapshot = _snapshot(state)
    view, _ = _board(snapshot, state)

    hit = _button(view, "guess:p")
    miss = _button(view, "guess:x")
    unused = _button(view, "guess:a")

    assert hit.disabled is True and hit.style is ButtonStyle.success
    assert miss.disabled is True and miss.style is ButtonStyle.secondary
    assert unused.disabled is False and unused.style is ButtonStyle.primary


async def test_a_finished_game_disables_every_letter_and_offers_a_new_game() -> None:
    state = _state(guessed=list("planet"))
    snapshot = _snapshot(state, status=GameStatus.FINISHED)
    view, _ = _board(snapshot, state)

    assert all(_button(view, f"guess:{letter}").disabled for letter in ALPHABET)
    assert _button(view, "again").label == "New game"


async def test_a_loss_shows_the_shared_solo_result() -> None:
    state = _state(guessed=list("zxqjvk"), lives=0)
    snapshot = _snapshot(state, status=GameStatus.FINISHED)
    snapshot = snapshot.model_copy(
        update={"players": [snapshot.players[0].model_copy(update={"outcome": Outcome.LOSS})]},
    )
    view, _ = _board(snapshot, state)

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert "**🏳️ You lose.**" in contents


async def test_a_letter_click_guesses_and_redraws_the_board() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=7)
    await _button(view, "guess:p").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 7, "guess:p")
    assert interaction.response.defer_calls
    assert interaction.edit_original


async def test_a_non_player_is_refused_and_the_board_is_left_alone() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)
    services.game.play = AsyncMock(side_effect=NotPlaying)

    interaction = FakeInteraction(user_id=8)
    await _button(view, "guess:p").callback(as_interaction(interaction))

    assert interaction.followup.messages[0]["ephemeral"] is True
    assert interaction.edit_original == []


async def test_new_game_starts_a_fresh_hangman_on_the_same_message() -> None:
    state = _state(guessed=list("planet"))
    snapshot = _snapshot(state, status=GameStatus.FINISHED)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=7)
    await _button(view, "again").callback(as_interaction(interaction))

    services.game.create_lobby.assert_awaited_once_with("hangman", 7, 1, 1000, stake=0)
    services.game.start.assert_awaited_once_with(snapshot.game.game_id, 7)
    services.game.attach_board.assert_awaited_once_with(snapshot.game.game_id, 1000, 100)
    assert isinstance(interaction.edit_original[0]["view"], HangmanView)


async def test_new_game_refuses_a_non_player() -> None:
    state = _state(guessed=list("planet"))
    snapshot = _snapshot(state, status=GameStatus.FINISHED)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=8)
    await _button(view, "again").callback(as_interaction(interaction))

    assert interaction.response.messages[0]["ephemeral"] is True
    services.game.create_lobby.assert_not_awaited()
