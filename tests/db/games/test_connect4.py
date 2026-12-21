"""A real Connect 4 match settles the pot and records both rating scopes."""

import pytest

from songbird.db.models.games.game import GameStatus, Outcome
from songbird.db.session import Database
from songbird.games.connect4 import Connect4Engine, Connect4State
from tests.support.games import make_harness

pytestmark = pytest.mark.db

# Seat 0 builds a horizontal line on the bottom row while seat 1 stacks on top.
MOVES = [
    (1, 0),
    (2, 0),
    (1, 1),
    (2, 1),
    (1, 2),
    (2, 2),
    (1, 3),
]


async def test_a_connect4_win_settles_the_pot_and_the_ratings(db: Database) -> None:
    harness = make_harness(db, registry={"connect4": Connect4Engine()})
    lobby = await harness.game.create_lobby("connect4", 1, 1, 1000, stake=100)
    await harness.game.join(lobby.game.game_id, 2)
    started = await harness.game.start(lobby.game.game_id, 1)

    snapshot = started
    for user_id, column in MOVES:
        snapshot = await harness.game.play(started.game.game_id, user_id, f"drop:{column}")

    assert snapshot.game.status is GameStatus.FINISHED
    assert {player.seat: player.outcome for player in snapshot.players} == {
        0: Outcome.WIN,
        1: Outcome.LOSS,
    }

    state = harness.game.state(snapshot.game)
    assert isinstance(state, Connect4State)
    assert state.winner == 0

    assert (await harness.wallet.get(1)).balance == 600
    assert (await harness.wallet.get(2)).balance == 400
    assert await harness.leaderboard.rating(1, "connect4", 1) > 1000
    assert await harness.leaderboard.rating(2, "connect4", 1) < 1000
    assert await harness.leaderboard.rating(1, "connect4", None) > 1000
