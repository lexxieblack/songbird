"""Connect 4 board buttons, turn wiring, and rejection paths."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus, Outcome
from songbird.games.base import NotPlaying
from songbird.games.connect4 import CELLS, COLUMNS, EMPTY, Connect4Engine, Connect4State
from songbird.ui.games.connect4 import Connect4View
from songbird.utils import emojis
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, container_of

pytestmark = pytest.mark.discord

ENGINE = Connect4Engine()


def _state(**filled: int) -> Connect4State:
    board = [EMPTY] * CELLS
    for name, disc in filled.items():
        row, column = int(name[1]), int(name[3])
        board[row * COLUMNS + column] = disc
    return Connect4State(board=board, seed="seed")


def _snapshot(
    state: Connect4State | None = None,
    *,
    status: GameStatus = GameStatus.ACTIVE,
    bet: int = 0,
) -> GameSnapshot:
    now = datetime.now(UTC)
    game = Game(
        game_id=uuid4(),
        kind="connect4",
        guild_id=1,
        channel_id=1000,
        message_id=100,
        host_id=7,
        invitee_id=None,
        capacity=2,
        bet=bet,
        status=status,
        state=(state or _state()).model_dump(mode="json"),
        state_version=1,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(hours=1),
    )
    players = [
        GamePlayer(
            game_id=game.game_id,
            user_id=user_id,
            seat=seat,
            outcome=None,
            stake=bet,
            rating_before=None,
            rating_after=None,
        )
        for seat, user_id in enumerate((7, 9))
    ]
    return GameSnapshot(game=game, players=players)


def _services(state: Connect4State, snapshot: GameSnapshot) -> Any:
    return SimpleNamespace(
        game=SimpleNamespace(
            engine=lambda _kind: ENGINE,
            meta=lambda _kind: ENGINE.meta,
            state=lambda _game: state,
            play=AsyncMock(return_value=snapshot),
            resign=AsyncMock(return_value=snapshot),
            get=AsyncMock(return_value=snapshot),
        ),
    )


def _board(snapshot: GameSnapshot, state: Connect4State) -> tuple[Connect4View, Any]:
    services = _services(state, snapshot)
    return Connect4View(snapshot, cast(Any, services)), services


async def test_every_column_gets_a_button_with_the_game_id() -> None:
    snapshot = _snapshot()
    view, _ = _board(snapshot, _state())

    first = button_in(view, "1")
    last = button_in(view, "7")

    assert first.custom_id == f"game:{snapshot.game.game_id}:drop:0"
    assert last.custom_id == f"game:{snapshot.game.game_id}:drop:6"
    assert first.disabled is False


async def test_a_full_column_is_disabled() -> None:
    state = _state(r0c2=1, r1c2=2, r2c2=1, r3c2=2, r4c2=1, r5c2=2)
    snapshot = _snapshot(state)
    view, _ = _board(snapshot, state)

    assert button_in(view, "3").disabled is True
    assert button_in(view, "4").disabled is False


async def test_a_finished_game_disables_every_button() -> None:
    snapshot = _snapshot(status=GameStatus.FINISHED)
    view, _ = _board(snapshot, _state(r5c0=1, r5c1=1, r5c2=1, r5c3=1))

    assert all(button_in(view, label).disabled for label in ("1", "2", "3", "4", "5", "6", "7", "Resign"))


async def test_the_board_mentions_who_moves_next() -> None:
    state = _state()
    view, _ = _board(_snapshot(state), state)

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert any("<@7> to move." in content for content in contents)
    assert any(f"{emojis.TURN_ARROW} 🔴 <@7>" in content for content in contents)
    assert any(f"{emojis.BLANK_BLOCK} 🟡 <@9>" in content for content in contents)


async def test_a_resigned_game_says_who_forfeited() -> None:
    snapshot = _snapshot(status=GameStatus.FINISHED)
    players = [
        player.model_copy(update={"outcome": Outcome.WIN if player.seat == 0 else Outcome.FORFEIT}) for player in snapshot.players
    ]
    snapshot = snapshot.model_copy(update={"players": players})
    view, _ = _board(snapshot, _state())

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert "**🏳️ <@9> forfeited.**\n**👑 <@7> wins.**" in contents
    assert "-# Game over." in contents
    assert not any("to move" in content for content in contents)


async def test_a_column_click_plays_the_move_and_redraws_the_board() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=7)
    await button_in(view, "4").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 7, "drop:3")
    assert interaction.response.defer_calls
    assert interaction.edit_original


async def test_resign_calls_the_service_forfeit() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=7)
    await button_in(view, "Resign").callback(as_interaction(interaction))

    services.game.resign.assert_awaited_once_with(snapshot.game.game_id, 7)
    assert interaction.edit_original


async def test_a_non_player_is_refused_without_touching_the_board() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)
    services.game.play = AsyncMock(side_effect=NotPlaying)

    interaction = FakeInteraction(user_id=8)
    await button_in(view, "4").callback(as_interaction(interaction))

    assert interaction.followup.messages[0]["ephemeral"] is True
    assert interaction.edit_original == []
