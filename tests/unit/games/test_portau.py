"""Portau rules: placement scoring, Jokers, trades, discards, and the solo bot."""

import json
from collections import Counter
from typing import Literal

import pytest

from songbird.games.base import InvalidMove, NotYourTurn
from songbird.games.portau import (
    HAND_SIZE,
    JOKER,
    MAX_TRADES,
    RANKS,
    SLOTS,
    PortauEngine,
    PortauPlayer,
    PortauState,
    SoloPortauEngine,
    is_joker,
    points_for,
    slot_for,
)

VERSUS = PortauEngine()
SOLO = SoloPortauEngine()

DECK = ["9S", "10S", "JS", "QS", "KS", "2C", "3C", "4C", "5C"]


def make_board(*cards: tuple[int, str]) -> list[str | None]:
    board: list[str | None] = [None] * SLOTS
    for slot, card in cards:
        board[slot] = card
    return board


def make_state(
    *,
    board: list[str | None] | None = None,
    hands: list[list[str]] | None = None,
    fresh: list[list[bool]] | None = None,
    scores: tuple[int, int] = (0, 0),
    trades: tuple[int, int] = (MAX_TRADES, MAX_TRADES),
    turn: Literal[0, 1] = 0,
    deck: list[str] | None = None,
    deck_index: int = 0,
    seed: str = "seed",
) -> PortauState:
    board = list(board) if board is not None else [None] * SLOTS
    hands = hands if hands is not None else [["AS", "2S", "3S", "4S"], ["5S", "6S", "7S", "8S"]]
    fresh = fresh if fresh is not None else [[False] * len(hand) for hand in hands]
    players = [
        PortauPlayer(hand=hands[index], fresh=fresh[index], score=scores[index], trades_left=trades[index]) for index in range(2)
    ]
    return PortauState(
        deck=deck if deck is not None else list(DECK),
        deck_index=deck_index,
        board=board,
        players=players,
        turn=turn,
        seed=seed,
    )


def full_board() -> list[str | None]:
    return [RANKS[slot] + "S" for slot in range(SLOTS)]


def test_opening_deal_is_a_full_deck_with_a_non_joker_starting_card() -> None:
    for seed in ("a", "b", "c", "seed"):
        state = VERSUS.initial([1, 2], seed=seed, bet=0)

        opening = [card for card in state.board if card is not None]
        assert len(opening) == 1
        assert not is_joker(opening[0])
        assert state.board[slot_for(opening[0])] == opening[0]
        assert [len(player.hand) for player in state.players] == [HAND_SIZE, HAND_SIZE]
        assert len(state.deck) == 56 - 1 - 2 * HAND_SIZE
        assert state.turn in (0, 1)

        assert Counter(opening + state.deck + state.players[0].hand + state.players[1].hand) == Counter(
            [rank + suit for suit in ("S", "M", "B", "C") for rank in RANKS] + [JOKER] * 4
        )

    assert VERSUS.initial([1, 2], seed="seed", bet=0).model_dump() == VERSUS.initial([1, 2], seed="seed", bet=0).model_dump()


def test_initial_rejects_the_wrong_player_count() -> None:
    with pytest.raises(InvalidMove):
        VERSUS.initial([1], seed="seed", bet=0)
    with pytest.raises(InvalidMove):
        SOLO.initial([1, 2], seed="seed", bet=0)


def test_solo_initial_is_free_and_can_start_with_either_player() -> None:
    bot_first = SOLO.initial([7], seed="s0", bet=0)
    human_first = SOLO.initial([7], seed="s1", bet=0)

    assert bot_first.turn == 1
    assert sum(card is not None for card in bot_first.board) == 1
    assert human_first.turn == 0
    assert sum(card is not None for card in human_first.board) == 1

    resolved = SOLO.act(bot_first, 0, "auto")
    assert resolved.turn == 0
    assert sum(card is not None for card in resolved.board) == 2

    with pytest.raises(InvalidMove, match="free"):
        SOLO.initial([7], seed="seed", bet=10)
    with pytest.raises(InvalidMove, match="free"):
        SOLO.initial([7], seed="seed", bet=0, start=5)


def test_solo_bot_turn_steps_match_the_auto_action() -> None:
    state = SOLO.initial([7], seed="s0", bet=0)
    steps = SOLO.bot_turn_steps(state)

    assert steps
    assert steps[-1] == SOLO.act(state, 0, "auto")
    with pytest.raises(InvalidMove, match="not due"):
        SOLO.act(steps[-1], 0, "auto")


def test_scoring_uses_nearest_occupied_neighbours() -> None:
    board = make_board((1, "2S"), (3, "4S"), (8, "9S"), (12, "KS"))

    assert points_for(board, 0) == 2  # Ace at the edge
    assert points_for(board, 5) == 4  # 6 between 4 and 9, uneven distances
    assert points_for(board, 10) == 7  # Jack exactly between 9 and K
    assert points_for(board, 12) == 2  # King at the edge
    assert points_for(make_board((0, "AS"), (12, "KS")), 6) == 7
    assert points_for(make_board((0, "AS"), (12, "KS")), 2) == 4


def test_a_joker_on_the_board_counts_as_an_occupied_slot() -> None:
    board = make_board((3, "4S"), (6, JOKER))

    assert points_for(board, 5) == 4
    board = make_board((0, "AS"), (6, JOKER))
    assert points_for(board, 3) == 7


def test_placing_a_card_scores_it_and_draws_one() -> None:
    state = make_state(board=make_board((0, "AS")), hands=[["2S", "5S", "9S", "JS"], ["3S", "4S", "6S", "7S"]])
    after = VERSUS.act(state, 0, "play:0")

    assert after.board[1] == "2S"
    assert after.players[0].score == 2
    assert after.players[0].hand == ["5S", "9S", "JS", "9S"]
    assert after.players[0].fresh == [False] * HAND_SIZE
    assert after.turn == 1
    assert after.deck_index == 1
    assert VERSUS.legal_actions(after, 0) == []
    assert len(VERSUS.legal_actions(after, 1)) > 0


def test_a_card_can_only_visit_its_own_rank_slot() -> None:
    state = make_state(board=make_board((1, "2S")), turn=0)

    with pytest.raises(InvalidMove, match="filled"):
        VERSUS.act(state, 0, "play:1")  # 2S cannot be played once its slot is filled


def test_joker_placement_scores_like_the_slot_and_draws_one() -> None:
    state = make_state(
        board=make_board((0, "AS"), (12, "KS")),
        hands=[[JOKER, "2S", "3S", "4S"], ["5S", "6S", "7S", "8S"]],
    )

    assert "play:0:6" in VERSUS.legal_actions(state, 0)
    after = VERSUS.act(state, 0, "play:0:6")

    assert after.board[6] == JOKER
    assert after.players[0].score == 7
    assert after.players[0].hand == ["2S", "3S", "4S", "9S"]
    assert after.turn == 1


def test_joker_must_choose_an_empty_slot() -> None:
    state = make_state(
        board=make_board((0, "AS")),
        hands=[[JOKER, "2S", "3S", "4S"], ["5S", "6S", "7S", "8S"]],
    )

    with pytest.raises(InvalidMove, match="slot"):
        VERSUS.act(state, 0, "play:0")
    with pytest.raises(InvalidMove, match="filled"):
        VERSUS.act(state, 0, "play:0:0")
    with pytest.raises(InvalidMove):
        VERSUS.act(state, 0, "play:0:13")


def test_playing_the_real_card_on_a_joker_steals_it_for_nothing() -> None:
    state = make_state(
        board=make_board((0, "AS"), (6, JOKER)),
        hands=[["2S", "7S", "3S", "4S"], ["5S", "6S", "8S", "9S"]],
    )

    assert "play:1" in VERSUS.legal_actions(state, 0)
    after = VERSUS.act(state, 0, "play:1")

    assert after.board[6] == "7S"
    assert after.players[0].hand == ["2S", "3S", "4S", JOKER]
    assert after.players[0].score == 0
    assert after.turn == 1
    assert after.deck_index == 0  # no draw on a steal


def test_trade_costs_one_point_and_keeps_the_turn() -> None:
    state = make_state(
        scores=(5, 0),
        trades=(3, 4),
        deck=["QS", "10S"],
        hands=[["AS", "2S", "3S", "4S"], ["5S", "6S", "7S", "8S"]],
    )
    after = VERSUS.act(state, 0, "trade:0")

    assert after.players[0].score == 4
    assert after.players[0].trades_left == 2
    assert after.players[0].hand == ["2S", "3S", "4S", "QS"]
    assert after.players[0].fresh == [False, False, False, True]
    assert after.turn == 0
    assert after.deck_index == 1
    assert "trade:3" not in VERSUS.legal_actions(after, 0)
    with pytest.raises(InvalidMove, match="cannot be traded again"):
        VERSUS.act(after, 0, "trade:3")


def test_trade_needs_a_point_a_trade_and_an_unfresh_card() -> None:
    state = make_state(scores=(0, 0))
    assert not any(action.startswith("trade:") for action in VERSUS.legal_actions(state, 0))
    with pytest.raises(InvalidMove, match="1 point"):
        VERSUS.act(state, 0, "trade:0")

    state = make_state(scores=(5, 0), trades=(0, 0))
    assert not any(action.startswith("trade:") for action in VERSUS.legal_actions(state, 0))
    with pytest.raises(InvalidMove, match="no trades"):
        VERSUS.act(state, 0, "trade:0")

    state = make_state(
        scores=(5, 0),
        fresh=[[True, False, False, False], [False] * 4],
    )
    with pytest.raises(InvalidMove):
        VERSUS.act(state, 0, "trade:0")


def test_jokers_can_be_traded_and_fresh_flags_reset_next_turn() -> None:
    state = make_state(
        scores=(5, 0),
        deck=["QS", "10S"],
        hands=[[JOKER, "2S", "3S", "4S"], ["5S", "6S", "7S", "8S"]],
    )
    after_trade = VERSUS.act(state, 0, "trade:0")
    assert after_trade.players[0].hand[-1] == "QS"
    assert after_trade.players[0].fresh[-1] is True

    after_play = VERSUS.act(after_trade, 0, "play:0")
    assert after_play.turn == 1
    assert after_play.players[0].fresh == [False] * HAND_SIZE


def test_discard_all_is_only_available_when_no_card_is_playable() -> None:
    board = make_board((0, "AS"), (1, "2S"), (2, "3S"), (3, "4S"))
    state = make_state(
        board=board,
        hands=[["AS", "2S", "3S", "4S"], ["5S", "6S", "7S", "8S"]],
        deck=["9S", "10S", "JS", "QS", "KS"],
    )

    assert "discard" in VERSUS.legal_actions(state, 0)
    after = VERSUS.act(state, 0, "discard")

    assert after.players[0].hand == ["9S", "10S", "JS", "QS"]
    assert after.deck_index == 4
    assert after.turn == 1
    assert after.board == board

    playable = make_state(board=make_board((0, "AS")), hands=[["2S", "3S", "4S", "5S"], ["6S", "7S", "8S", "9S"]])
    assert "discard" not in VERSUS.legal_actions(playable, 0)
    with pytest.raises(InvalidMove, match="no playable"):
        VERSUS.act(playable, 0, "discard")


def test_discard_is_available_after_trades_leave_no_playable_card() -> None:
    board = make_board((0, "AS"), (1, "2S"), (2, "3S"), (3, "4S"))
    state = make_state(
        board=board,
        scores=(1, 0),
        hands=[["AS", "2S", "3S", "4S"], ["5S", "6S", "7S", "8S"]],
        deck=["9S", "10S", "JS", "QS"],
    )

    legal = VERSUS.legal_actions(state, 0)
    assert "discard" in legal
    assert "trade:0" in legal
    after = VERSUS.act(state, 0, "discard")
    assert after.players[0].hand == ["9S", "10S", "JS", "QS"]
    assert after.players[0].score == 1


def test_finish_compares_scores_once_every_slot_is_filled() -> None:
    assert VERSUS.finish(make_state(board=make_board((0, "AS")))) is None

    board = full_board()
    won = VERSUS.finish(make_state(board=board, scores=(14, 9)))
    drawn = VERSUS.finish(make_state(board=board, scores=(12, 12)))
    lost = VERSUS.finish(make_state(board=board, scores=(8, 12)))

    assert won is not None and won.seats == {0: "win", 1: "loss"} and won.payouts is None
    assert drawn is not None and drawn.seats == {0: "draw", 1: "draw"} and drawn.payouts is None
    assert lost is not None and lost.seats == {0: "loss", 1: "win"} and lost.payouts is None

    solo_won = SOLO.finish(make_state(board=board, scores=(14, 9)))
    solo_drawn = SOLO.finish(make_state(board=board, scores=(12, 12)))
    solo_lost = SOLO.finish(make_state(board=board, scores=(8, 12)))
    assert solo_won is not None and solo_won.seats == {0: "win"}
    assert solo_drawn is not None and solo_drawn.seats == {0: "draw"}
    assert solo_lost is not None and solo_lost.seats == {0: "loss"}


def test_the_last_placement_ends_the_match_without_a_draw() -> None:
    board = make_board(*((slot, RANKS[slot] + "S") for slot in range(SLOTS - 1)))
    state = make_state(
        board=board,
        scores=(20, 20),
        hands=[["KS", "AS", "2S", "3S"], ["5S", "6S", "7S", "8S"]],
    )
    after = VERSUS.act(state, 0, "play:0")

    assert all(card is not None for card in after.board)
    assert after.players[0].score == 22
    assert after.deck_index == 0
    finish = VERSUS.finish(after)
    assert finish is not None
    assert finish.seats == {0: "win", 1: "loss"}


def test_legal_actions_respect_turn_and_the_finished_board() -> None:
    state = make_state(board=make_board((0, "AS")), turn=0)
    assert any(action.startswith("play:") for action in VERSUS.legal_actions(state, 0))
    assert VERSUS.legal_actions(state, 1) == []
    with pytest.raises(NotYourTurn):
        VERSUS.act(state, 1, "play:0")

    finished = make_state(board=full_board(), turn=0)
    assert VERSUS.legal_actions(finished, 0) == []
    with pytest.raises(InvalidMove, match="over"):
        VERSUS.act(finished, 0, "play:0")


def test_public_text_is_board_only_and_state_round_trips_json() -> None:
    state = VERSUS.initial([1, 2], seed="seed", bet=0)
    text = VERSUS.public_text(state)

    assert "Board" in text
    assert "Scores" in text
    assert "wins" not in text.lower()
    assert "draw" not in text.lower()

    payload = json.dumps(state.model_dump(mode="json"))
    restored = PortauState.model_validate_json(payload)
    assert restored == state


def test_state_validation_rejects_a_card_in_the_wrong_slot() -> None:
    with pytest.raises(ValueError, match="slot"):
        make_state(board=make_board((2, "AS")))


def test_solo_bot_reply_is_deterministic() -> None:
    first = SOLO.initial([7], seed="seed", bet=0)
    second = SOLO.initial([7], seed="seed", bet=0)
    action = next(action for action in SOLO.legal_actions(first, 0) if action.startswith("play:"))

    assert SOLO.act(first, 0, action).model_dump() == SOLO.act(second, 0, action).model_dump()


def test_solo_bot_looks_ahead_before_taking_a_seven() -> None:
    board = make_board((0, "AS"), (3, "4S"), (8, "9S"), (12, "KS"))
    state = make_state(
        board=board,
        hands=[["8S", "AS", "4S", "2S"], ["6S", "7S", "4S", "AS"]],
        turn=1,
    )

    after = SOLO._bot_turn(state)

    assert after.board[5] == "6S"
    assert after.board[6] is None
    assert after.players[1].score == 4
    assert after.turn == 0


def test_solo_bot_trades_dead_cards_then_plays() -> None:
    board = make_board(*((slot, RANKS[slot] + "S") for slot in range(4)))
    state = make_state(
        board=board,
        hands=[["5S", "6S", "7S", "8S"], ["2S", "3S", "4S", "AS"]],
        scores=(0, 2),
        trades=(4, 1),
        deck=["6S", "10S", "JS", "QS"],
        turn=1,
    )

    after = SOLO._bot_turn(state)

    assert after.board[5] == "6S"
    assert after.players[1].score == 3
    assert after.players[1].trades_left == 0
    assert after.turn == 0
    assert after.deck_index == 2


def test_solo_bot_discards_when_it_has_no_playable_card() -> None:
    board = make_board(*((slot, RANKS[slot] + "S") for slot in range(4)))
    state = make_state(
        board=board,
        hands=[["5S", "6S", "7S", "8S"], ["2S", "3S", "4S", "AS"]],
        deck=["6S", "10S", "JS", "QS", "KS"],
        turn=1,
    )

    after = SOLO._bot_turn(state)

    assert after.players[1].hand == ["6S", "10S", "JS", "QS"]
    assert after.deck_index == 4
    assert after.turn == 0
    assert after.board == board


def test_a_human_trade_does_not_trigger_a_bot_reply() -> None:
    state = make_state(scores=(2, 0), deck=["QS", "10S"], turn=0)

    after = SOLO.act(state, 0, "trade:0")

    assert after.turn == 0
    assert after.players[0].score == 1
    assert after.players[1].hand == ["5S", "6S", "7S", "8S"]


@pytest.mark.parametrize("seed", ["a", "b", "c"])
def test_solo_games_play_to_a_finish(seed: str) -> None:
    state = SOLO.initial([7], seed=seed, bet=0)
    for _ in range(200):
        finish = SOLO.finish(state)
        if finish is not None:
            assert finish.seats.keys() == {0}
            assert finish.seats[0] in {"win", "loss", "draw"}
            break
        if state.turn == 1:
            state = SOLO.act(state, 0, "auto")
            continue
        assert state.turn == 0
        actions = SOLO.legal_actions(state, 0)
        assert actions
        action = next((item for item in actions if item.startswith("play:")), actions[0])
        state = SOLO.act(state, 0, action)
    else:
        pytest.fail("solo game did not finish")
