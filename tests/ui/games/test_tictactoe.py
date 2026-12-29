"""Tic-Tac-Toe board buttons, both kinds, and the replay path."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from discord.ui import ActionRow, Button

from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus, Outcome
from songbird.games.base import NotPlaying
from songbird.games.tictactoe import (
    CELLS,
    CROSS,
    EMPTY,
    MARKS,
    NOUGHT,
    SoloTicTacToeEngine,
    TicTacToeEngine,
    TicTacToeState,
)
from songbird.ui.games.tictactoe import TicTacToeView
from songbird.utils import emojis
from tests.ui.fakes import FakeInteraction, as_interaction, container_of

pytestmark = pytest.mark.discord

VERSUS = TicTacToeEngine()
SOLO = SoloTicTacToeEngine()


def _state(**filled: int) -> TicTacToeState:
    board = [EMPTY] * CELLS
    for name, mark in filled.items():
        board[int(name[1])] = mark
    return TicTacToeState(board=board, seed="seed")


def _snapshot(
    state: TicTacToeState | None = None,
    *,
    kind: str = "tictactoe",
    status: GameStatus = GameStatus.ACTIVE,
    bet: int = 0,
) -> GameSnapshot:
    now = datetime.now(UTC)
    solo = kind == "tictactoe_solo"
    game = Game(
        game_id=uuid4(),
        kind=kind,
        guild_id=1,
        channel_id=1000,
        message_id=100,
        host_id=7,
        invitee_id=None,
        capacity=1 if solo else 2,
        bet=bet,
        status=status,
        state=(state or _state()).model_dump(mode="json"),
        state_version=1,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(minutes=15),
    )
    seats = (7,) if solo else (7, 9)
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
        for seat, user_id in enumerate(seats)
    ]
    return GameSnapshot(game=game, players=players)


def _services(state: TicTacToeState, snapshot: GameSnapshot) -> Any:
    engine = SOLO if snapshot.game.kind == "tictactoe_solo" else VERSUS
    return SimpleNamespace(
        game=SimpleNamespace(
            engine=lambda kind: SOLO if kind == "tictactoe_solo" else VERSUS,
            meta=lambda _kind: engine.meta,
            state=lambda _game: state,
            play=AsyncMock(return_value=snapshot),
            resign=AsyncMock(return_value=snapshot),
            get=AsyncMock(return_value=snapshot),
            create_lobby=AsyncMock(return_value=snapshot),
            start=AsyncMock(return_value=snapshot),
            attach_board=AsyncMock(return_value=snapshot),
        ),
    )


def _board(snapshot: GameSnapshot, state: TicTacToeState) -> tuple[TicTacToeView, Any]:
    services = _services(state, snapshot)
    return TicTacToeView(snapshot, cast(Any, services)), services


def _button(view: object, action: str) -> Any:
    for item in container_of(view).items:
        if not isinstance(item, ActionRow):
            continue
        for child in item.children:
            if isinstance(child, Button) and (child.custom_id or "").endswith(action):
                return child
    raise AssertionError(f"No button for {action!r}")


async def test_the_board_mentions_who_moves_next() -> None:
    snapshot = _snapshot()
    view, _ = _board(snapshot, _state())

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert any("<@7> to move." in content for content in contents)
    assert any(
        f"{emojis.TURN_ARROW} {MARKS[CROSS]} <@7>\n{emojis.BLANK_BLOCK} {MARKS[NOUGHT]} <@9>" in content for content in contents
    )


async def test_every_cell_gets_a_button_with_the_game_id() -> None:
    snapshot = _snapshot()
    view, _ = _board(snapshot, _state())

    for cell in range(CELLS):
        assert _button(view, f"place:{cell}").custom_id == f"game:{snapshot.game.game_id}:place:{cell}"


async def test_an_occupied_cell_is_disabled_and_an_empty_one_is_not() -> None:
    state = _state(c0=CROSS)
    snapshot = _snapshot(state)
    view, _ = _board(snapshot, state)

    assert _button(view, "place:0").disabled is True
    assert _button(view, "place:1").disabled is False


async def test_a_finished_versus_game_disables_every_cell_and_resign() -> None:
    state = _state(c0=CROSS, c1=CROSS, c2=CROSS)
    snapshot = _snapshot(state, status=GameStatus.FINISHED)
    view, _ = _board(snapshot, state)

    assert all(_button(view, f"place:{cell}").disabled for cell in range(CELLS))
    assert _button(view, "resign").disabled is True
    with pytest.raises(AssertionError):
        _button(view, "again")


async def test_a_finished_solo_game_offers_a_replay_instead_of_resign() -> None:
    state = _state(c0=CROSS, c1=CROSS, c2=CROSS)
    snapshot = _snapshot(state, kind="tictactoe_solo", status=GameStatus.FINISHED)
    view, _ = _board(snapshot, state)

    assert _button(view, "again").label == "Play again"
    assert all(_button(view, f"place:{cell}").disabled for cell in range(CELLS))
    with pytest.raises(AssertionError):
        _button(view, "resign")


async def test_a_cell_click_plays_the_move_and_redraws_the_board() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=7)
    await _button(view, "place:4").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 7, "place:4")
    assert interaction.response.defer_calls
    assert interaction.edit_original


async def test_resign_calls_the_service_forfeit() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=7)
    await _button(view, "resign").callback(as_interaction(interaction))

    services.game.resign.assert_awaited_once_with(snapshot.game.game_id, 7)
    assert interaction.edit_original


async def test_a_non_player_is_refused_and_the_board_is_left_alone() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)
    services.game.play = AsyncMock(side_effect=NotPlaying)

    interaction = FakeInteraction(user_id=8)
    await _button(view, "place:4").callback(as_interaction(interaction))

    assert interaction.followup.messages[0]["ephemeral"] is True
    assert interaction.edit_original == []


async def test_play_again_starts_a_fresh_solo_game_on_the_same_message() -> None:
    state = _state(c0=CROSS, c1=CROSS, c2=CROSS)
    snapshot = _snapshot(state, kind="tictactoe_solo", status=GameStatus.FINISHED)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=7)
    await _button(view, "again").callback(as_interaction(interaction))

    services.game.create_lobby.assert_awaited_once_with("tictactoe_solo", 7, 1, 1000, stake=0)
    services.game.start.assert_awaited_once_with(snapshot.game.game_id, 7)
    services.game.attach_board.assert_awaited_once_with(snapshot.game.game_id, 1000, 100)
    assert isinstance(interaction.edit_original[0]["view"], TicTacToeView)


async def test_play_again_refuses_a_non_player() -> None:
    state = _state(c0=CROSS, c1=CROSS, c2=CROSS)
    snapshot = _snapshot(state, kind="tictactoe_solo", status=GameStatus.FINISHED)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=8)
    await _button(view, "again").callback(as_interaction(interaction))

    assert interaction.response.messages[0]["ephemeral"] is True
    services.game.create_lobby.assert_not_awaited()


async def test_a_won_versus_board_crowns_the_winner_and_flags_the_loser() -> None:
    state = _state(c0=CROSS, c1=CROSS, c2=CROSS)
    snapshot = _snapshot(state, status=GameStatus.FINISHED)
    players = [
        player.model_copy(update={"outcome": Outcome.WIN if player.seat == 0 else Outcome.LOSS}) for player in snapshot.players
    ]
    snapshot = snapshot.model_copy(update={"players": players})
    view, _ = _board(snapshot, state)

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert "**🏳️ <@9> loses.**\n**👑 <@7> wins.**" in contents


async def test_a_forfeited_versus_board_names_the_winner() -> None:
    state = _state()
    snapshot = _snapshot(state, status=GameStatus.FINISHED)
    players = [
        player.model_copy(update={"outcome": Outcome.WIN if player.seat == 0 else Outcome.FORFEIT}) for player in snapshot.players
    ]
    snapshot = snapshot.model_copy(update={"players": players})
    view, _ = _board(snapshot, state)

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert "**🏳️ <@9> forfeited.**\n**👑 <@7> wins.**" in contents
    assert not any(MARKS[NOUGHT] in content and "to move" in content for content in contents)
