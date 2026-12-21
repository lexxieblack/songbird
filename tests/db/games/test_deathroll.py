"""A real Deathroll match settles the pot and records stats without touching ELO."""

import pytest

from songbird.db.models.games.game import GameSnapshot, GameStatus, Outcome
from songbird.db.session import Database
from songbird.games.base import InvalidBet
from songbird.games.deathroll import DeathrollEngine, DeathrollState
from tests.support.games import GamesHarness, make_harness

pytestmark = pytest.mark.db


async def _play_to_the_end(harness: GamesHarness, snapshot: GameSnapshot) -> GameSnapshot:
    for _ in range(1000):
        if snapshot.game.status is GameStatus.FINISHED:
            return snapshot
        state = harness.game.state(snapshot.game)
        assert isinstance(state, DeathrollState)
        roller = next(player for player in snapshot.players if player.seat == state.turn)
        snapshot = await harness.game.play(snapshot.game.game_id, roller.user_id, "roll")
    raise AssertionError("the game did not finish")


async def test_a_deathroll_win_settles_the_pot_and_the_stats(db: Database) -> None:
    harness = make_harness(db, registry={"deathroll": DeathrollEngine()})
    lobby = await harness.game.create_lobby("deathroll", 1, 1, 1000, stake=100)
    await harness.game.join(lobby.game.game_id, 2)
    started = await harness.game.start(lobby.game.game_id, 1)

    snapshot = await _play_to_the_end(harness, started)

    outcomes = {player.seat: player.outcome for player in snapshot.players}
    assert set(outcomes.values()) == {Outcome.WIN, Outcome.LOSS}
    winner = next(seat for seat, outcome in outcomes.items() if outcome is Outcome.WIN)
    loser = 1 - winner

    assert (await harness.wallet.get(1 + winner)).balance == 600
    assert (await harness.wallet.get(1 + loser)).balance == 400

    stats = await harness.leaderboard.stats(1 + winner, "deathroll", 1)
    assert stats is not None
    assert stats.wins == 1
    assert stats.rating == 1000


async def test_the_paid_table_refuses_a_free_lobby(db: Database) -> None:
    harness = make_harness(db, registry={"deathroll": DeathrollEngine()})

    with pytest.raises(InvalidBet):
        await harness.game.create_lobby("deathroll", 1, 1, 1000, stake=0)


async def test_the_free_table_refuses_a_start_below_the_minimum(db: Database) -> None:
    harness = make_harness(db, registry={"deathroll_free": DeathrollEngine(free=True)})

    with pytest.raises(InvalidBet):
        await harness.game.create_lobby("deathroll_free", 1, 1, 1000, start=1)


async def test_the_free_table_records_the_win_without_moving_money(db: Database) -> None:
    harness = make_harness(db, registry={"deathroll_free": DeathrollEngine(free=True)})
    lobby = await harness.game.create_lobby("deathroll_free", 1, 1, 1000, start=500)
    await harness.game.join(lobby.game.game_id, 2)
    started = await harness.game.start(lobby.game.game_id, 1)

    assert started.game.bet == 500
    state = harness.game.state(started.game)
    assert isinstance(state, DeathrollState)
    assert state.last_roll == 500

    snapshot = await _play_to_the_end(harness, started)

    assert snapshot.game.status is GameStatus.FINISHED
    assert (await harness.wallet.get(1)).balance == 500
    assert (await harness.wallet.get(2)).balance == 500

    stats = await harness.leaderboard.stats(1, "deathroll_free", 1)
    assert stats is not None
    assert stats.wins + stats.losses == 1
    assert stats.rating == 1000
