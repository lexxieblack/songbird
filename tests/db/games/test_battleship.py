"""A real Battleship match settles the pot and records both rating scopes."""

from typing import cast

import pytest

from songbird.db.models.games.game import GameStatus, Outcome
from songbird.db.session import Database
from songbird.games.battleship import CELLS, BattleshipEngine, BattleshipState
from tests.support.games import make_harness

pytestmark = pytest.mark.db


async def test_a_battleship_win_settles_the_pot_and_the_ratings(db: Database) -> None:
    harness = make_harness(db, registry={"battleship": BattleshipEngine()})
    lobby = await harness.game.create_lobby("battleship", 1, 1, 1000, stake=100)
    await harness.game.join(lobby.game.game_id, 2)
    started = await harness.game.start(lobby.game.game_id, 1)

    awaiting = await harness.game.play(started.game.game_id, 1, "confirm")
    awaiting = await harness.game.play(started.game.game_id, 2, "confirm")
    state = harness.game.state(awaiting.game)
    assert isinstance(state, BattleshipState)

    ships = {cell for ship in state.sides[0].ships for cell in ship.cells}
    snapshot = awaiting
    for target in sorted({cell for ship in state.sides[1].ships for cell in ship.cells}):
        while cast(BattleshipState, harness.game.state(snapshot.game)).turn != 0:
            fired = set(cast(BattleshipState, harness.game.state(snapshot.game)).sides[1].shots)
            miss = next(cell for cell in range(CELLS) if cell not in ships and cell not in fired)
            snapshot = await harness.game.play(started.game.game_id, 2, f"fire:{miss}")
        snapshot = await harness.game.play(started.game.game_id, 1, f"fire:{target}")

    assert snapshot.game.status is GameStatus.FINISHED
    assert {player.seat: player.outcome for player in snapshot.players} == {
        0: Outcome.WIN,
        1: Outcome.LOSS,
    }

    assert (await harness.wallet.get(1)).balance == 600
    assert (await harness.wallet.get(2)).balance == 400
    assert await harness.leaderboard.rating(1, "battleship", 1) > 1000
    assert await harness.leaderboard.rating(2, "battleship", 1) < 1000
    assert await harness.leaderboard.rating(1, "battleship", None) > 1000
