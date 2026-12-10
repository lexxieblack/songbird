"""Connect 4 rules: gravity, wins on every axis, draws, and rejections."""

from typing import cast

import pytest

from songbird.games.base import InvalidMove, NotYourTurn
from songbird.games.connect4 import CELLS, COLUMNS, EMPTY, Connect4Engine, Connect4State

ENGINE = Connect4Engine()

# A full board with 21 discs each and no four in a row. Reached from a shuffled
# search; it is only a state fixture, not a claim about legal move order.
DRAW_BOARD = [
    2,
    1,
    2,
    1,
    2,
    2,
    2,
    2,
    1,
    2,
    1,
    2,
    1,
    2,
    2,
    2,
    1,
    2,
    1,
    1,
    1,
    1,
    2,
    1,
    2,
    1,
    2,
    2,
    1,
    2,
    1,
    1,
    2,
    1,
    1,
    2,
    1,
    2,
    1,
    1,
    2,
    1,
]


def board(**cells: int) -> list[int]:
    """Build a board from `r0c0=1` style keywords; everything else stays empty."""
    layout = [EMPTY] * CELLS
    for name, disc in cells.items():
        row, column = int(name[1]), int(name[3])
        layout[row * COLUMNS + column] = disc
    return layout


def state_with(layout: list[int], turn: int = 0, *, bet: int = 0, winner: int | None = None) -> Connect4State:
    return Connect4State(board=layout, turn=turn, winner=winner, seed="seed", bet=bet)


def drop(layout: list[int], column: int, seat: int = 0) -> Connect4State:
    return cast(Connect4State, Connect4Engine().act(state_with(layout, turn=seat), seat, f"drop:{column}"))


def test_initial_is_an_empty_board_with_red_to_move() -> None:
    state = ENGINE.initial([1, 2], seed="seed", bet=0)

    assert isinstance(state, Connect4State)
    assert state.board == [EMPTY] * CELLS
    assert state.turn == 0
    assert state.winner is None


def test_initial_rejects_anything_but_two_players() -> None:
    with pytest.raises(InvalidMove):
        ENGINE.initial([1], seed="seed", bet=0)


def test_a_disc_falls_to_the_lowest_empty_cell() -> None:
    state = drop([EMPTY] * CELLS, 3)

    assert state.board[5 * COLUMNS + 3] == 1
    assert state.board.count(EMPTY) == CELLS - 1
    assert state.turn == 1


def test_horizontal_win() -> None:
    layout = board(r5c0=1, r5c1=1, r5c2=1)

    state = drop(layout, 3)

    assert state.winner == 0
    assert ENGINE.finish(state) is not None


def test_vertical_win() -> None:
    layout = board(r5c0=1, r4c0=1, r3c0=1)

    state = drop(layout, 0)

    assert state.winner == 0


def test_diagonal_up_win() -> None:
    layout = board(r5c0=1, r4c1=1, r3c2=1, r3c3=2, r4c3=2, r5c3=2)

    state = drop(layout, 3)

    assert state.winner == 0
    assert state.board[2 * COLUMNS + 3] == 1


def test_diagonal_down_win() -> None:
    layout = board(r2c0=1, r3c1=1, r4c2=1)

    state = drop(layout, 3)

    assert state.winner == 0
    assert state.board[5 * COLUMNS + 3] == 1


def test_edge_column_win() -> None:
    layout = board(r5c6=1, r5c5=1, r5c4=1)

    state = drop(layout, 3)

    assert state.winner == 0


def test_a_win_does_not_mistake_the_opponents_three_for_a_line() -> None:
    layout = board(r5c0=2, r5c1=2, r5c2=2, r5c4=1, r5c5=1, r5c6=1)

    state = drop(layout, 3)

    assert state.winner == 0


def test_a_full_board_with_no_line_is_a_draw() -> None:
    state = state_with(DRAW_BOARD)

    finish = ENGINE.finish(state)

    assert finish is not None
    assert finish.seats == {0: "draw", 1: "draw"}
    assert finish.payouts == {0: 0, 1: 0}


def test_a_win_pays_the_whole_pot_once() -> None:
    layout = board(r5c0=2, r5c1=1, r5c2=1, r5c3=1)

    state = drop(layout, 4)
    finish = ENGINE.finish(state)

    assert finish is not None
    assert finish.seats == {0: "win", 1: "loss"}
    assert finish.payouts == {0: 0}


def test_a_wagered_win_takes_the_opponents_stake() -> None:
    layout = board(r5c0=2, r5c1=1, r5c2=1, r5c3=1)

    state = drop(layout, 4, seat=0)
    state = state.model_copy(update={"bet": 100})
    finish = ENGINE.finish(state)

    assert finish is not None
    assert finish.payouts == {0: 200}


def test_a_wagered_draw_refunds_each_stake() -> None:
    finish = ENGINE.finish(state_with(DRAW_BOARD, bet=100))

    assert finish is not None
    assert finish.payouts == {0: 100, 1: 100}


def test_an_empty_column_is_legal_and_a_full_one_is_not() -> None:
    layout = board(r5c2=1, r4c2=2, r3c2=1, r2c2=2, r1c2=1, r0c2=2)

    assert "drop:2" not in ENGINE.legal_actions(state_with(layout), 0)
    assert "drop:3" in ENGINE.legal_actions(state_with(layout), 0)


def test_acting_out_of_turn_is_rejected_and_does_not_change_the_board() -> None:
    with pytest.raises(NotYourTurn):
        ENGINE.act(state_with([EMPTY] * CELLS), 1, "drop:0")


def test_a_full_column_is_rejected() -> None:
    layout = board(r0c2=1, r1c2=1, r2c2=1, r3c2=1, r4c2=1, r5c2=1)

    with pytest.raises(InvalidMove, match="full"):
        ENGINE.act(state_with(layout), 0, "drop:2")


@pytest.mark.parametrize("action", ["drop:7", "drop:-1", "drop:x", "drop", "flip:0", ""])
def test_a_bad_action_is_rejected(action: str) -> None:
    with pytest.raises(InvalidMove):
        ENGINE.act(state_with([EMPTY] * CELLS), 0, action)


def test_a_move_after_a_win_is_rejected() -> None:
    with pytest.raises(InvalidMove, match="over"):
        ENGINE.act(state_with([EMPTY] * CELLS, winner=0), 0, "drop:0")


def test_a_move_on_a_full_board_is_rejected() -> None:
    with pytest.raises(InvalidMove, match="over"):
        ENGINE.act(state_with(DRAW_BOARD), 0, "drop:0")


def test_legal_actions_follow_the_turn_and_stop_after_a_win() -> None:
    won = state_with(board(r5c0=1, r5c1=1, r5c2=1, r5c3=1))

    assert ENGINE.legal_actions(state_with([EMPTY] * CELLS), 1) == []
    assert ENGINE.legal_actions(state_with([EMPTY] * CELLS), 0) == [f"drop:{column}" for column in range(COLUMNS)]
    assert ENGINE.legal_actions(won, 1) == []


def test_public_text_shows_the_grid_and_the_turn() -> None:
    text = ENGINE.public_text(state_with(board(r5c0=1, r5c1=2)))

    assert text.count("⚪") == CELLS - 2
    assert "🔴🟡" in text
    assert "🔴 to move." in text


def test_public_text_announces_the_winner() -> None:
    text = ENGINE.public_text(state_with(board(r5c0=2), winner=1))

    assert "🟡 wins." in text


def test_state_round_trips_through_json() -> None:
    state = drop([EMPTY] * CELLS, 3)

    restored = Connect4State.model_validate(state.model_dump(mode="json"))

    assert restored == state


def test_state_rejects_a_board_of_the_wrong_size() -> None:
    with pytest.raises(ValueError):
        Connect4State(board=[EMPTY] * (CELLS - 1))


def test_state_rejects_an_unknown_disc() -> None:
    with pytest.raises(ValueError):
        Connect4State(board=[EMPTY] * (CELLS - 1) + [3])
