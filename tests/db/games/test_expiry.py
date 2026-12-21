"""Expiry refunds exactly once and records no outcome."""

from datetime import UTC, datetime, timedelta

import pytest

from songbird.db.models.games.game import GameStatus
from songbird.db.session import Database
from tests.support.games import make_harness

pytestmark = pytest.mark.db


async def test_an_expired_lobby_refunds_the_host_once(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=100)
    assert (await harness.wallet.get(1)).balance == 400

    expired = await harness.game.expire_due(datetime.now(UTC) + timedelta(hours=1))

    assert len(expired) == 1
    assert expired[0].game.status is GameStatus.EXPIRED
    assert (await harness.wallet.get(1)).balance == 500

    again = await harness.game.expire_due(datetime.now(UTC) + timedelta(hours=2))
    assert again == []
    assert (await harness.wallet.get(1)).balance == 500
    assert lobby.game.bet == 100


async def test_an_expired_match_refunds_both_seats_and_records_no_stats(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=100)

    expired = await harness.game.expire_due(datetime.now(UTC) + timedelta(hours=25))

    assert len(expired) == 1
    assert expired[0].game.status is GameStatus.EXPIRED
    assert all(player.outcome is None for player in expired[0].players)
    assert (await harness.wallet.get(1)).balance == 500
    assert (await harness.wallet.get(2)).balance == 500
    assert await harness.leaderboard.stats(1, "dummy", 1) is None
    assert await harness.leaderboard.stats(2, "dummy", 1) is None
    assert started.game.status is GameStatus.ACTIVE


async def test_abandon_refunds_both_seats_and_marks_the_game(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=100)

    count = await harness.game.abandon_for_user(1)

    assert count == 1
    snapshot = await harness.game.get(started.game.game_id)
    assert snapshot is not None
    assert snapshot.game.status is GameStatus.ABANDONED
    assert all(player.outcome is None for player in snapshot.players)
    assert (await harness.wallet.get(1)).balance == 500
    assert (await harness.wallet.get(2)).balance == 500

    assert await harness.game.abandon_for_user(1) == 0
