"""A real Blackjack hand escrows, settles, and refunds through one wallet."""

from datetime import UTC, datetime, timedelta
from typing import Literal

import pytest

from songbird.db.models.games.game import GameStatus, Outcome
from songbird.db.models.games.wallet import LedgerReason
from songbird.db.session import Database
from songbird.games.base import InsufficientFunds
from songbird.games.blackjack import BlackjackEngine, BlackjackState
from tests.support.games import make_harness

pytestmark = pytest.mark.db

Phase = Literal["player", "dealer", "done"]


def _state(
    player: list[str],
    dealer: list[str],
    *,
    bet: int = 100,
    phase: Phase = "player",
    shoe: list[str] | None = None,
) -> BlackjackState:
    return BlackjackState(
        shoe=shoe or ["2C"] * 60,
        shoe_index=0,
        player=player,
        dealer=dealer,
        bet=bet,
        phase=phase,
        seed="seed",
    )


def _engine(opening: BlackjackState) -> BlackjackEngine:
    class FixedEngine(BlackjackEngine):
        def initial(
            self,
            players: list[int],
            *,
            seed: str,
            bet: int,
            start: int | None = None,
            context: object = None,
        ) -> BlackjackState:
            del players, seed, bet, start, context
            return opening

    return FixedEngine()


async def test_a_normal_win_settles_the_payout_and_the_stats(db: Database) -> None:
    harness = make_harness(db, registry={"blackjack": _engine(_state(["10S", "10H"], ["10D", "7C"]))})
    lobby = await harness.game.create_lobby("blackjack", 1, 1, None, stake=100)
    assert (await harness.wallet.get(1)).balance == 400

    started = await harness.game.start(lobby.game.game_id, 1)
    assert started.game.status is GameStatus.ACTIVE

    snapshot = await harness.game.play(started.game.game_id, 1, "stand")

    assert snapshot.game.status is GameStatus.FINISHED
    assert {player.seat: player.outcome for player in snapshot.players} == {0: Outcome.WIN}
    wallet = await harness.wallet.get(1)
    assert wallet.balance == 600
    assert wallet.lifetime_earned == 100

    stats = await harness.leaderboard.stats(1, "blackjack", 1)
    assert stats is not None
    assert (stats.wins, stats.losses, stats.draws) == (1, 0, 0)
    assert stats.rating == 1000
    assert await harness.leaderboard.rating(1, "blackjack", None) == 1000


async def test_a_push_refunds_the_stake_and_records_a_draw(db: Database) -> None:
    harness = make_harness(db, registry={"blackjack": _engine(_state(["10S", "8H"], ["10D", "8C"]))})
    lobby = await harness.game.create_lobby("blackjack", 1, 1, None, stake=100)
    started = await harness.game.start(lobby.game.game_id, 1)

    snapshot = await harness.game.play(started.game.game_id, 1, "stand")

    assert {player.seat: player.outcome for player in snapshot.players} == {0: Outcome.DRAW}
    wallet = await harness.wallet.get(1)
    assert wallet.balance == 500
    assert wallet.lifetime_earned == 0
    stats = await harness.leaderboard.stats(1, "blackjack", 1)
    assert stats is not None
    assert stats.draws == 1


async def test_a_natural_settles_on_the_deal(db: Database) -> None:
    opening = _state(["AS", "KH"], ["9D", "7C"], phase="done")
    harness = make_harness(db, registry={"blackjack": _engine(opening)})
    lobby = await harness.game.create_lobby("blackjack", 1, 1, None, stake=100)

    started = await harness.game.start(lobby.game.game_id, 1)

    assert started.game.status is GameStatus.FINISHED
    assert {player.seat: player.outcome for player in started.players} == {0: Outcome.WIN}
    assert (await harness.wallet.get(1)).balance == 650


async def test_a_double_escrows_once_and_settles_at_the_doubled_stake(db: Database) -> None:
    opening = _state(["10S", "2H"], ["6D", "KS"], shoe=["9H", "AS"] + ["2C"] * 40)
    harness = make_harness(db, registry={"blackjack": _engine(opening)})
    lobby = await harness.game.create_lobby("blackjack", 1, 1, None, stake=100)
    started = await harness.game.start(lobby.game.game_id, 1)

    snapshot = await harness.game.play(started.game.game_id, 1, "double")

    assert snapshot.game.status is GameStatus.FINISHED
    assert snapshot.players[0].stake == 200
    wallet = await harness.wallet.get(1)
    assert wallet.balance == 700
    assert wallet.lifetime_earned == 200


async def test_a_double_that_cannot_be_covered_leaves_the_hand_untouched(db: Database) -> None:
    opening = _state(["10S", "2H"], ["6D", "KS"], shoe=["9H", "AS"] + ["2C"] * 40)
    harness = make_harness(db, registry={"blackjack": _engine(opening)}, starting_balance=150)
    lobby = await harness.game.create_lobby("blackjack", 1, 1, None, stake=100)
    started = await harness.game.start(lobby.game.game_id, 1)

    with pytest.raises(InsufficientFunds):
        await harness.game.play(started.game.game_id, 1, "double")

    current = await harness.game.get(started.game.game_id)
    assert current is not None
    assert current.game.status is GameStatus.ACTIVE
    assert current.players[0].stake == 100
    assert (await harness.wallet.get(1)).balance == 50


async def test_expiry_refunds_the_stake_exactly_once(db: Database) -> None:
    harness = make_harness(db, registry={"blackjack": _engine(_state(["10S", "8H"], ["10D", "7C"]))})
    lobby = await harness.game.create_lobby("blackjack", 1, 1, None, stake=100)
    started = await harness.game.start(lobby.game.game_id, 1)
    assert (await harness.wallet.get(1)).balance == 400

    expired = await harness.game.expire_due(datetime.now(UTC) + timedelta(minutes=11))
    again = await harness.game.expire_due(datetime.now(UTC) + timedelta(minutes=12))

    assert [snapshot.game.game_id for snapshot in expired] == [started.game.game_id]
    assert again == []
    assert (await harness.wallet.get(1)).balance == 500


async def test_the_ledger_can_replay_escrow_and_settlement(db: Database) -> None:
    harness = make_harness(db, registry={"blackjack": _engine(_state(["10S", "10H"], ["10D", "7C"]))})
    lobby = await harness.game.create_lobby("blackjack", 1, 1, None, stake=100)
    started = await harness.game.start(lobby.game.game_id, 1)
    await harness.game.play(started.game.game_id, 1, "stand")

    reasons = {entry.reason for entry in await harness.wallet.history(1)}

    assert LedgerReason.BET_ESCROW in reasons
    assert LedgerReason.GAME_SETTLEMENT in reasons
