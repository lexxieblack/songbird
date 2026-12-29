"""The Deathroll board: one roll, one resign, and a board that only edits in place."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus, Outcome
from songbird.games.base import NotYourTurn
from songbird.games.deathroll import DeathrollEngine, DeathrollState, Roll
from songbird.ui.games.deathroll import DeathrollView
from songbird.utils import emojis
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, container_of

pytestmark = pytest.mark.discord

ENGINE = DeathrollEngine()
FREE = DeathrollEngine(free=True)


def _state(*, ceiling: int = 100) -> DeathrollState:
    return DeathrollState(last_roll=ceiling, seed="seed")


def _snapshot(
    state: DeathrollState | None = None,
    *,
    kind: str = "deathroll",
    status: GameStatus = GameStatus.ACTIVE,
    bet: int = 100,
) -> GameSnapshot:
    now = datetime.now(UTC)
    game = Game(
        game_id=uuid4(),
        kind=kind,
        guild_id=1,
        channel_id=1000,
        message_id=100,
        host_id=7,
        invitee_id=None,
        capacity=2,
        bet=bet,
        status=status,
        state=(state or _state(ceiling=bet or 100)).model_dump(mode="json"),
        state_version=1,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(hours=24),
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


def _services(state: DeathrollState, snapshot: GameSnapshot) -> Any:
    engine = FREE if snapshot.game.kind == "deathroll_free" else ENGINE
    return SimpleNamespace(
        game=SimpleNamespace(
            engine=lambda _kind: engine,
            meta=lambda _kind: engine.meta,
            state=lambda _game: state,
            play=AsyncMock(return_value=snapshot),
            resign=AsyncMock(return_value=snapshot),
            get=AsyncMock(return_value=snapshot),
        ),
    )


def _board(snapshot: GameSnapshot, state: DeathrollState) -> tuple[DeathrollView, Any]:
    services = _services(state, snapshot)
    return DeathrollView(snapshot, cast(Any, services)), services


def _texts(view: object) -> list[str]:
    return [item.content for item in container_of(view).items if hasattr(item, "content")]


async def test_the_board_has_one_roll_and_one_resign_button() -> None:
    snapshot = _snapshot()
    view, _ = _board(snapshot, _state())

    assert button_in(view, "Roll").custom_id == f"game:{snapshot.game.game_id}:roll"
    assert button_in(view, "Resign").custom_id == f"game:{snapshot.game.game_id}:resign"
    assert button_in(view, "Roll").disabled is False


async def test_a_finished_game_disables_both_buttons_and_names_the_loser() -> None:
    state = DeathrollState(
        last_roll=100,
        turn=0,
        roll_count=2,
        recent=[Roll(seat=0, value=5), Roll(seat=1, value=1)],
        seed="seed",
    )
    snapshot = _snapshot(state, status=GameStatus.FINISHED)
    snapshot.players[0].outcome = Outcome.WIN
    snapshot.players[1].outcome = Outcome.LOSS
    view, _ = _board(snapshot, state)

    assert button_in(view, "Roll").disabled is True
    assert button_in(view, "Resign").disabled is True
    assert any("**🏳️ <@9> loses.**\n**👑 <@7> wins.**" in text for text in _texts(view))


async def test_the_board_names_the_seat_on_turn_and_the_range() -> None:
    state = _state(ceiling=100)
    snapshot = _snapshot(state)
    view, _ = _board(snapshot, state)

    texts = "\n".join(_texts(view))

    assert f"**{emojis.TURN_ARROW} <@7>'s turn.**" in texts
    assert f"-# {emojis.TURN_ARROW} <@7>" in texts
    assert f"-# {emojis.BLANK_BLOCK} <@9>" in texts
    assert "**Range 1–100**" in texts
    assert "No rolls yet." in texts


async def test_a_free_board_says_free_table() -> None:
    state = _state(ceiling=1_000_000)
    snapshot = _snapshot(state, kind="deathroll_free", bet=0)
    view, _ = _board(snapshot, state)

    texts = "\n".join(_texts(view))

    assert "Free table" in texts
    assert "**Range 1–1,000,000**" in texts


async def test_a_roll_click_plays_the_roll_and_redraws_the_board() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)

    interaction = FakeInteraction(user_id=7)
    await button_in(view, "Roll").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 7, "roll")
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


async def test_an_off_turn_click_is_refused_without_touching_the_board() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view, services = _board(snapshot, state)
    services.game.play = AsyncMock(side_effect=NotYourTurn)

    interaction = FakeInteraction(user_id=9)
    await button_in(view, "Roll").callback(as_interaction(interaction))

    assert interaction.followup.messages[0]["ephemeral"] is True
    assert interaction.edit_original == []
