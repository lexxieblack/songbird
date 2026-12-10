"""Blackjack rules: hand values, the S17 dealer, doubles, and the house paytable."""

from typing import Literal, cast

import pytest

from songbird.games.base import InvalidMove
from songbird.games.blackjack import BlackjackEngine, BlackjackState, is_soft, value

ENGINE = BlackjackEngine()
Phase = Literal["player", "dealer", "done"]


def state_with(
    player: list[str],
    dealer: list[str],
    *,
    bet: int = 100,
    phase: Phase = "player",
    doubled: bool = False,
    shoe: list[str] | None = None,
) -> BlackjackState:
    return BlackjackState(
        shoe=shoe or ["2C"] * 60,
        shoe_index=0,
        player=player,
        dealer=dealer,
        bet=bet,
        doubled=doubled,
        phase=phase,
        seed="seed",
    )


@pytest.mark.parametrize(
    ("hand", "total"),
    [
        (["AS"], 11),
        (["AS", "9H"], 20),
        (["AS", "AH", "9D"], 21),
        (["AS", "AH", "AD"], 13),
        (["AS", "AH", "AD", "9C"], 12),
        (["KS", "QH"], 20),
        (["10S", "9H"], 19),
        (["10S", "9H", "5D"], 24),
    ],
)
def test_hand_value_counts_aces_at_one_or_eleven(hand: list[str], total: int) -> None:
    assert value(hand) == total


@pytest.mark.parametrize(
    ("hand", "soft"),
    [
        (["AS"], True),
        (["AS", "6H"], True),
        (["AS", "9H", "9D"], False),
        (["AS", "AH", "9D"], True),
        (["KS", "QH"], False),
    ],
)
def test_soft_hands_still_count_an_ace_as_eleven(hand: list[str], soft: bool) -> None:
    assert is_soft(hand) is soft


def test_initial_deals_two_cards_each_from_a_six_deck_shoe() -> None:
    state = ENGINE.initial([1], seed="seed", bet=100)

    assert isinstance(state, BlackjackState)
    assert len(state.player) == 2
    assert len(state.dealer) == 2
    assert len(state.shoe) == 312
    assert state.shoe_index == 4
    assert state.bet == 100


def test_initial_rejects_a_table_that_is_not_one_player() -> None:
    with pytest.raises(InvalidMove):
        ENGINE.initial([1, 2], seed="seed", bet=100)


def test_initial_rejects_a_zero_bet() -> None:
    with pytest.raises(InvalidMove, match="bet"):
        ENGINE.initial([1], seed="seed", bet=0)


def test_the_dealer_stands_on_soft_seventeen() -> None:
    state = state_with(["10S", "8H"], ["AS", "6D"])
    dealt = cast(BlackjackState, ENGINE.act(state, 0, "stand"))

    assert dealt.phase == "done"
    assert len(dealt.dealer) == 2
    finish = ENGINE.finish(dealt)
    assert finish is not None
    assert finish.seats == {0: "win"}
    assert finish.payouts == {0: 200}


def test_the_dealer_draws_until_seventeen() -> None:
    state = state_with(["10S", "8H"], ["6D", "10C"], shoe=["5S"] + ["2C"] * 40)
    dealt = cast(BlackjackState, ENGINE.act(state, 0, "stand"))

    assert value(dealt.dealer) == 21
    finish = ENGINE.finish(dealt)
    assert finish is not None
    assert finish.seats == {0: "loss"}
    assert finish.payouts == {0: 0}


def test_a_dealer_bust_pays_the_player() -> None:
    state = state_with(["8H", "3H", "4C", "6C"], ["8C", "5H", "9H"], phase="done")

    finish = ENGINE.finish(state)

    assert finish is not None
    assert finish.seats == {0: "win"}
    assert finish.payouts == {0: 200}


def test_a_player_bust_still_loses_when_the_dealer_also_busts() -> None:
    state = state_with(["10H", "6H", "7C"], ["8C", "5H", "9H"], phase="done")

    finish = ENGINE.finish(state)

    assert finish is not None
    assert finish.seats == {0: "loss"}
    assert finish.payouts == {0: 0}


def test_a_natural_beats_a_three_card_twenty_one() -> None:
    natural = state_with(["AS", "KH"], ["7S", "7D", "7C"], phase="done")

    finish = ENGINE.finish(natural)

    assert finish is not None
    assert finish.seats == {0: "win"}
    assert finish.payouts == {0: 250}


def test_a_three_card_twenty_one_loses_to_a_dealer_natural() -> None:
    dealt = state_with(["7S", "7D", "7C"], ["AS", "KH"], phase="done")

    finish = ENGINE.finish(dealt)

    assert finish is not None
    assert finish.seats == {0: "loss"}
    assert finish.payouts == {0: 0}


def test_both_naturals_push() -> None:
    state = state_with(["AS", "KH"], ["AD", "QC"], phase="done")

    finish = ENGINE.finish(state)

    assert finish is not None
    assert finish.seats == {0: "draw"}
    assert finish.payouts == {0: 100}


def test_a_double_takes_one_card_and_doubles_the_stake() -> None:
    state = state_with(["10S", "2H"], ["6D", "KS"], shoe=["9H", "AS"] + ["2C"] * 40)

    assert ENGINE.extra_stake(state, "double") == 100
    dealt = cast(BlackjackState, ENGINE.act(state, 0, "double"))

    assert dealt.doubled is True
    assert dealt.bet == 200
    assert len(dealt.player) == 3
    assert dealt.phase == "done"
    finish = ENGINE.finish(dealt)
    assert finish is not None
    assert finish.payouts == {0: 400}


def test_a_double_win_returns_four_times_the_original_bet() -> None:
    state = state_with(["10S", "2H"], ["6D", "KS"], shoe=["9H", "AS"] + ["2C"] * 40)
    dealt = cast(BlackjackState, ENGINE.act(state, 0, "double"))

    finish = ENGINE.finish(dealt)

    assert finish is not None
    assert finish.seats == {0: "win"}
    assert finish.payouts == {0: 400}


def test_a_bust_loses_without_the_dealer_drawing() -> None:
    state = state_with(["10S", "6H"], ["5D", "6C"], shoe=["10D"] + ["2C"] * 40)

    dealt = cast(BlackjackState, ENGINE.act(state, 0, "hit"))

    assert value(dealt.player) == 26
    assert dealt.phase == "done"
    assert len(dealt.dealer) == 2
    finish = ENGINE.finish(dealt)
    assert finish is not None
    assert finish.seats == {0: "loss"}


def test_a_hit_to_twenty_one_stands_without_another_click() -> None:
    state = state_with(["10S", "6H"], ["5D", "6C"], shoe=["5S", "10C"] + ["2C"] * 40)

    dealt = cast(BlackjackState, ENGINE.act(state, 0, "hit"))

    assert value(dealt.player) == 21
    assert dealt.phase == "done"


@pytest.mark.parametrize("action", ["double", "flip", ""])
def test_double_is_only_available_on_the_first_two_cards(action: str) -> None:
    state = state_with(["10S", "2H", "3D"], ["5D", "6C"])

    if action == "double":
        with pytest.raises(InvalidMove, match="first two"):
            ENGINE.act(state, 0, action)
    else:
        with pytest.raises(InvalidMove):
            ENGINE.act(state, 0, action)


def test_an_action_after_the_hand_is_finished_is_rejected() -> None:
    state = state_with(["10S", "8H"], ["5D", "6C"], phase="done")

    with pytest.raises(InvalidMove, match="finished"):
        ENGINE.act(state, 0, "hit")


def test_legal_actions_offer_double_only_on_the_first_two_cards() -> None:
    first = state_with(["10S", "2H"], ["5D", "6C"])
    later = state_with(["10S", "2H", "3D"], ["5D", "6C"])
    done = state_with(["10S", "8H"], ["5D", "6C"], phase="done")

    assert ENGINE.legal_actions(first, 0) == ["hit", "stand", "double"]
    assert ENGINE.legal_actions(later, 0) == ["hit", "stand"]
    assert ENGINE.legal_actions(done, 0) == []


def test_the_hole_card_stays_hidden_until_the_hand_is_done() -> None:
    playing = ENGINE.public_text(state_with(["10S", "8H"], ["5D", "6C"]))
    finished = ENGINE.public_text(state_with(["10S", "8H"], ["5D", "6C"], phase="done"))

    assert ":flower_playing_cards:" in playing
    assert "6:clubs:" not in playing
    assert ":flower_playing_cards:" not in finished
    assert "6:clubs:" in finished


def test_a_short_shoe_is_reshuffled_to_a_full_six_decks() -> None:
    state = state_with(["10S", "2H"], ["5D", "6C"], shoe=["9H"] * 10)

    dealt = cast(BlackjackState, ENGINE.act(state, 0, "hit"))

    assert len(dealt.shoe) == 312
    assert dealt.shoe_index == 1
    assert len(dealt.player) == 3


def test_finish_is_none_while_the_player_is_still_playing() -> None:
    assert ENGINE.finish(state_with(["10S", "8H"], ["5D", "6C"])) is None


def test_result_text_is_only_available_once_the_hand_is_done() -> None:
    playing = state_with(["10S", "8H"], ["5D", "6C"])
    push = state_with(["KS", "5D", "2H"], ["2C", "QS", "5C"], phase="done")

    assert ENGINE.result_text(playing) is None
    assert ENGINE.result_text(push) == "It is a draw."


def test_state_round_trips_through_json() -> None:
    state = cast(BlackjackState, ENGINE.act(state_with(["10S", "8H"], ["5D", "6C"]), 0, "stand"))

    restored = BlackjackState.model_validate(state.model_dump(mode="json"))

    assert restored == state
