"""Hangman through the shared service: settlement and stats, no wallet movement."""

import pytest

from songbird.db.models.games.game import GameSnapshot, GameStatus, Outcome
from songbird.db.session import Database
from songbird.games.hangman import HangmanEngine
from tests.support.games import GamesHarness, make_harness

pytestmark = pytest.mark.db

STARTING_BALANCE = 500


async def _started(db: Database) -> tuple[GamesHarness, GameSnapshot]:
    harness = make_harness(db, registry={"hangman": HangmanEngine(["planet"])})
    lobby = await harness.game.create_lobby("hangman", 1, 1, 1000, stake=0)
    started = await harness.game.start(lobby.game.game_id, 1)
    return harness, started


async def test_six_misses_finish_with_a_loss_and_record_stats(db: Database) -> None:
    harness, started = await _started(db)

    snapshot = started
    for letter in "zxqjvk":
        snapshot = await harness.game.play(started.game.game_id, 1, f"guess:{letter}")

    assert snapshot.game.status is GameStatus.FINISHED
    assert {player.seat: player.outcome for player in snapshot.players} == {0: Outcome.LOSS}
    stats = await harness.leaderboard.stats(1, "hangman", 1)
    assert stats is not None
    assert (stats.wins, stats.losses, stats.draws) == (0, 1, 0)
    assert (await harness.wallet.get(1)).balance == STARTING_BALANCE


async def test_a_full_reveal_finishes_with_a_win_and_records_stats(db: Database) -> None:
    harness, started = await _started(db)

    snapshot = started
    for letter in "planet":
        snapshot = await harness.game.play(started.game.game_id, 1, f"guess:{letter}")

    assert snapshot.game.status is GameStatus.FINISHED
    assert {player.seat: player.outcome for player in snapshot.players} == {0: Outcome.WIN}
    stats = await harness.leaderboard.stats(1, "hangman", 1)
    assert stats is not None
    assert (stats.wins, stats.losses, stats.draws) == (1, 0, 0)
    assert (await harness.wallet.get(1)).balance == STARTING_BALANCE
