"""Tic-Tac-Toe rules: every line, draws, rejections, and the solo bot."""

from typing import cast

import pytest

from songbird.games.base import InvalidMove, NotYourTurn
from songbird.games.tictactoe import CELLS, CROSS, EMPTY, MARKS, NOUGHT, TicTacToeEngine, TicTacToeState

VERSUS = TicTacToeEngine()
SOLO = TicTacToeEngine(solo=True)

LINES = (
    (0, 1, 2),
    (3, 4, 5),
    (6, 7, 8),
    (0, 3, 6),
    (1, 4, 7),
    (2, 5, 8),
    (0, 4, 8),
    (2, 4, 6),
)

DRAW_BOARD = [1, 2, 1, 1, 2, 2, 2, 1, 1]


def state_with(board: list[int], turn: int = 0, *, bet: int = 0, seed: str = "seed") -> TicTacToeState:
    return TicTacToeState(board=board, turn=turn, bet=bet, seed=seed)


def place(engine: TicTacToeEngine, state: TicTacToeState, cell: int, seat: int = 0) -> TicTacToeState:
    return cast(TicTacToeState, engine.act(state, seat, f"place:{cell}"))


def test_initial_is_an_empty_board_with_cross_to_move() -> None:
    state = VERSUS.initial([1, 2], seed="seed", bet=0)

    assert isinstance(state, TicTacToeState)
    assert state.board == [EMPTY] * CELLS
    assert state.turn == 0


def test_initial_rejects_the_wrong_player_count() -> None:
    with pytest.raises(InvalidMove):
        VERSUS.initial([1], seed="seed", bet=0)
    with pytest.raises(InvalidMove):
        SOLO.initial([1, 2], seed="seed", bet=0)


def test_solo_initial_refuses_a_stake() -> None:
    with pytest.raises(InvalidMove, match="free"):
        SOLO.initial([1], seed="seed", bet=10)


@pytest.mark.parametrize("line", LINES)
def test_every_line_wins(line: tuple[int, int, int]) -> None:
    first, second, third = line
    board = [EMPTY] * CELLS
    board[first] = board[second] = CROSS

    state = place(VERSUS, state_with(board), third)
    finish = VERSUS.finish(state)

    assert finish is not None
    assert finish.seats == {0: "win", 1: "loss"}
    assert finish.payouts == {0: 0}


def test_a_full_board_with_no_line_is_a_draw() -> None:
    finish = VERSUS.finish(state_with(DRAW_BOARD))

    assert finish is not None
    assert finish.seats == {0: "draw", 1: "draw"}
    assert finish.payouts == {0: 0, 1: 0}


def test_a_wagered_win_takes_the_whole_pot() -> None:
    board = [CROSS, CROSS, EMPTY, NOUGHT, NOUGHT, EMPTY, EMPTY, EMPTY, EMPTY]

    finish = VERSUS.finish(place(VERSUS, state_with(board, bet=100), 2))

    assert finish is not None
    assert finish.payouts == {0: 200}


def test_a_wagered_draw_refunds_each_stake() -> None:
    finish = VERSUS.finish(state_with(DRAW_BOARD, bet=100))

    assert finish is not None
    assert finish.payouts == {0: 100, 1: 100}


def test_legal_actions_follow_the_turn() -> None:
    state = state_with([EMPTY] * CELLS)

    assert len(VERSUS.legal_actions(state, 0)) == CELLS
    assert VERSUS.legal_actions(state, 1) == []
    assert VERSUS.legal_actions(place(VERSUS, state, 4), 0) == []
    assert len(VERSUS.legal_actions(place(VERSUS, state, 4), 1)) == CELLS - 1


def test_acting_out_of_turn_is_rejected() -> None:
    with pytest.raises(NotYourTurn):
        VERSUS.act(state_with([EMPTY] * CELLS), 1, "place:0")


def test_an_occupied_cell_is_rejected() -> None:
    board = [CROSS, EMPTY, EMPTY, EMPTY, EMPTY, EMPTY, EMPTY, EMPTY, EMPTY]

    with pytest.raises(InvalidMove, match="taken"):
        VERSUS.act(state_with(board), 0, "place:0")


@pytest.mark.parametrize("action", ["place:9", "place:-1", "place:x", "place", "drop:0", ""])
def test_a_bad_action_is_rejected(action: str) -> None:
    with pytest.raises(InvalidMove):
        VERSUS.act(state_with([EMPTY] * CELLS), 0, action)


def test_a_move_after_a_win_is_rejected() -> None:
    board = [CROSS, CROSS, CROSS, EMPTY, EMPTY, EMPTY, EMPTY, EMPTY, EMPTY]

    with pytest.raises(InvalidMove, match="over"):
        VERSUS.act(state_with(board, turn=1), 1, "place:3")


def test_a_move_on_a_full_board_is_rejected() -> None:
    with pytest.raises(InvalidMove, match="over"):
        VERSUS.act(state_with(DRAW_BOARD, turn=1), 1, "place:0")


def test_public_text_reports_the_state_of_play() -> None:
    assert VERSUS.public_text(state_with([EMPTY] * CELLS)) == f"{MARKS[CROSS]} to move."
    assert "draw" in VERSUS.public_text(state_with(DRAW_BOARD))
    assert SOLO.public_text(state_with([EMPTY] * CELLS)) == "Your move."


def test_solo_lets_the_human_open_and_answers_in_one_action() -> None:
    state = cast(TicTacToeState, SOLO.initial([7], seed="seed", bet=0))

    assert state.turn == 0
    with pytest.raises(NotYourTurn):
        SOLO.act(state, 1, "place:0")

    after = place(SOLO, state, 4)

    assert after.board[4] == CROSS
    assert after.board.count(NOUGHT) == 1
    assert after.board.count(EMPTY) == CELLS - 2
    assert after.turn == 0


def test_the_solo_bot_takes_a_win() -> None:
    board = [NOUGHT, NOUGHT, EMPTY, CROSS, CROSS, EMPTY, EMPTY, EMPTY, EMPTY]

    after = place(SOLO, state_with(board), 8)

    assert after.board[2] == NOUGHT
    finish = SOLO.finish(after)
    assert finish is not None
    assert finish.seats == {0: "loss"}
    assert finish.payouts == {0: 0}


def test_the_solo_bot_blocks_a_threat() -> None:
    board = [CROSS, CROSS, EMPTY, EMPTY, EMPTY, EMPTY, EMPTY, EMPTY, EMPTY]

    after = place(SOLO, state_with(board), 8)

    assert after.board[2] == NOUGHT
    assert after.board.count(CROSS) == 3


def test_the_solo_bot_is_deterministic_for_a_seed() -> None:
    state = state_with([EMPTY] * CELLS, seed="same-seed")

    first = place(SOLO, state, 0)
    second = place(SOLO, state, 0)

    assert first.board == second.board


def test_solo_finishes_cover_win_draw_and_loss() -> None:
    won = SOLO.finish(state_with([CROSS, CROSS, CROSS, NOUGHT, NOUGHT, EMPTY, EMPTY, EMPTY, EMPTY]))
    drawn = SOLO.finish(state_with(DRAW_BOARD))
    lost = SOLO.finish(state_with([NOUGHT, NOUGHT, NOUGHT, CROSS, CROSS, EMPTY, EMPTY, EMPTY, EMPTY]))

    assert won is not None and won.seats == {0: "win"} and won.payouts == {0: 0}
    assert drawn is not None and drawn.seats == {0: "draw"} and drawn.payouts == {0: 0}
    assert lost is not None and lost.seats == {0: "loss"} and lost.payouts == {0: 0}
