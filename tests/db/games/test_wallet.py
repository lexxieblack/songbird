"""Wallet invariants: starting grant, one claim per day, no overdraft, replayable ledger."""

from datetime import date

import pytest

from songbird.db.session import Database
from songbird.games.base import InsufficientFunds
from tests.support.games import GamesHarness, make_harness

pytestmark = pytest.mark.db


async def _replay(harness: GamesHarness, user_id: int) -> tuple[int, int]:
    wallet = await harness.wallet.get(user_id)
    entries = await harness.wallet.history(user_id, 100)
    assert sum(entry.delta for entry in entries) == wallet.balance
    return wallet.balance, len(entries)


async def test_first_touch_grants_the_starting_balance_and_a_ledger_row(db: Database) -> None:
    harness = make_harness(db)

    wallet = await harness.wallet.get(1)

    assert wallet.balance == 500
    assert wallet.lifetime_earned == 0
    balance, rows = await _replay(harness, 1)
    assert (balance, rows) == (500, 1)


async def test_claim_is_once_per_day(db: Database) -> None:
    harness = make_harness(db)
    today = date(2026, 12, 9)

    first = await harness.wallet.claim(1, today)
    second = await harness.wallet.claim(1, today)
    tomorrow = await harness.wallet.claim(1, date(2026, 12, 10))

    assert first is not None and first.balance == 600
    assert second is None
    assert tomorrow is not None and tomorrow.balance == 700


async def test_escrow_refuses_to_overdraw_and_refund_restores(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)

    with pytest.raises(InsufficientFunds):
        await harness.wallet.escrow(1, 600, lobby.game.game_id)

    await harness.wallet.escrow(1, 200, lobby.game.game_id)
    assert (await harness.wallet.get(1)).balance == 300

    await harness.wallet.refund(1, 200, lobby.game.game_id)
    assert (await harness.wallet.get(1)).balance == 500
    await _replay(harness, 1)


async def test_settlement_counts_only_winnings_as_earned(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)
    await harness.wallet.escrow(1, 100, lobby.game.game_id)

    wallet = await harness.wallet.settle(1, lobby.game.game_id, gross=200, stake=100)

    assert wallet.balance == 600
    assert wallet.lifetime_earned == 100
    await _replay(harness, 1)


async def test_a_zero_payout_leaves_the_wallet_untouched(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)
    await harness.wallet.escrow(1, 100, lobby.game.game_id)

    wallet = await harness.wallet.settle(1, lobby.game.game_id, gross=0, stake=100)

    assert wallet.balance == 400
    assert wallet.lifetime_earned == 0
