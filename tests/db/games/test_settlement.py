"""Settlement: wallet, stats, ELO, resign, and idle claims."""

import pytest
from sqlalchemy import text

from songbird.db.models.games.game import GameStatus, Outcome
from songbird.db.session import Database
from songbird.games.base import InvalidMove
from tests.support.games import make_harness

pytestmark = pytest.mark.db


async def test_a_win_pays_the_pot_and_updates_both_leaderboards(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=100)

    finished = await harness.game.play(started.game.game_id, 1, "win")

    assert finished.game.status is GameStatus.FINISHED
    assert (await harness.wallet.get(1)).balance == 600
    assert (await harness.wallet.get(2)).balance == 400

    guild_winner = await harness.leaderboard.stats(1, "dummy", 1)
    guild_loser = await harness.leaderboard.stats(2, "dummy", 1)
    global_winner = await harness.leaderboard.stats(1, "dummy", None)
    assert guild_winner is not None and guild_winner.wins == 1
    assert guild_loser is not None and guild_loser.losses == 1
    assert guild_winner.rating > 1000 > guild_loser.rating
    assert global_winner is not None and global_winner.rating == guild_winner.rating

    before0, after0 = finished.players[0].rating_before, finished.players[0].rating_after
    before1, after1 = finished.players[1].rating_before, finished.players[1].rating_after
    assert before0 == 1000 and after0 is not None and after0 > 1000
    assert before1 == 1000 and after1 is not None and after1 < 1000


async def test_resign_awards_the_pot_and_records_a_forfeit(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=100)

    finished = await harness.game.resign(started.game.game_id, 1)

    outcomes = {player.seat: player.outcome for player in finished.players}
    assert outcomes == {0: Outcome.FORFEIT, 1: Outcome.WIN}
    assert (await harness.wallet.get(1)).balance == 400
    assert (await harness.wallet.get(2)).balance == 600
    stats = await harness.leaderboard.stats(2, "dummy", 1)
    assert stats is not None and stats.wins == 1


async def test_claim_idle_requires_a_stale_game(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=100)

    with pytest.raises(InvalidMove, match="still active"):
        await harness.game.claim_idle(started.game.game_id, 2)

    async with db.session() as repos:
        # The updated_at trigger would overwrite a backdated value, so disable it for this write.
        await repos.session.execute(text("ALTER TABLE game DISABLE TRIGGER game_set_updated_at"))
        await repos.session.execute(
            text("UPDATE game SET updated_at = now() - interval '11 minutes' WHERE game_id = :id"),
            {"id": started.game.game_id},
        )
        await repos.session.execute(text("ALTER TABLE game ENABLE TRIGGER game_set_updated_at"))

    finished = await harness.game.claim_idle(started.game.game_id, 2)

    assert finished.game.status is GameStatus.FINISHED
    assert (await harness.wallet.get(1)).balance == 400
    assert (await harness.wallet.get(2)).balance == 600
