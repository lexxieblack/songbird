"""Engine contract helpers: payouts, forfeits, and defaults."""

import pytest
from tests.support.games import DummyEngine, DummyState

from songbird.games.base import Finish, forfeit_finish, versus_payouts


def test_versus_winner_takes_the_pot() -> None:
    payouts = versus_payouts({0: "win", 1: "loss"}, {0: 50, 1: 50})
    assert payouts == {0: 100}


def test_versus_draw_refunds_both_stakes() -> None:
    payouts = versus_payouts({0: "draw", 1: "draw"}, {0: 50, 1: 50})
    assert payouts == {0: 50, 1: 50}


def test_versus_loss_keeps_nothing() -> None:
    payouts = versus_payouts({0: "loss", 1: "loss"}, {0: 50, 1: 50})
    assert payouts == {}


def test_two_winners_is_a_bug_not_a_payout() -> None:
    with pytest.raises(ValueError):
        versus_payouts({0: "win", 1: "win"}, {0: 50, 1: 50})


def test_forfeit_pays_the_opponent_and_records_the_forfeit() -> None:
    finish = forfeit_finish([0, 1], {0: 50, 1: 50}, resigning_seat=0)

    assert finish.seats == {0: "forfeit", 1: "win"}
    assert finish.payouts == {1: 100}
    assert finish.reason == "forfeit"


def test_solo_forfeit_refunds_the_only_stake() -> None:
    finish = forfeit_finish([0], {0: 50}, resigning_seat=0)

    assert finish.seats == {0: "forfeit"}
    assert finish.payouts == {0: 50}


def test_forfeit_rejects_an_unoccupied_seat() -> None:
    with pytest.raises(ValueError):
        forfeit_finish([0, 1], {0: 50, 1: 50}, resigning_seat=2)


def test_base_engine_defaults() -> None:
    engine = DummyEngine()

    assert engine.migrate({"raw": True}, 1) == {"raw": True}
    assert engine.legal_actions(DummyState(), 0) == []
    assert engine.private_text(DummyState(), 0) is None


def test_finish_is_a_plain_model() -> None:
    finish = Finish(seats={0: "win"}, payouts={0: 10}, reason="complete")
    assert finish.seats[0] == "win"
