"""Pure Tic-Tac-Toe: nine cells, eight lines, and a fallible bot.

The versus engine serves two humans. The solo engine subclasses it and owns the
bot reply, so neither class carries a mode flag through every rule.

No Discord, no clock, no randomness beyond the seed.
"""

import random
from typing import Final

from pydantic import BaseModel, Field, field_validator

from songbird.games.base import (
    BaseEngine,
    Finish,
    GameContext,
    GameMeta,
    InvalidMove,
    NotYourTurn,
)

CELLS: Final = 9
EMPTY: Final = 0
CROSS: Final = 1
NOUGHT: Final = 2

MARKS: Final = {EMPTY: "▫️", CROSS: "❌", NOUGHT: "⭕"}
_LINES: Final = (
    (0, 1, 2),
    (3, 4, 5),
    (6, 7, 8),
    (0, 3, 6),
    (1, 4, 7),
    (2, 5, 8),
    (0, 4, 8),
    (2, 4, 6),
)


class TicTacToeState(BaseModel):
    board: list[int] = Field(min_length=CELLS, max_length=CELLS)
    turn: int = Field(default=0, ge=0, le=1)
    seed: str = ""

    @field_validator("board")
    @classmethod
    def _valid_cells(cls, board: list[int]) -> list[int]:
        if any(cell not in MARKS for cell in board):
            raise ValueError("a cell must be empty or hold a mark")
        return board


class TicTacToeEngine(BaseEngine[TicTacToeState]):
    meta = GameMeta(
        kind="tictactoe",
        name="Tic-Tac-Toe",
        emoji="❌",
        players=2,
        rated=False,
        wagering=True,
        dm=True,
        min_bet=10,
    )
    state_model = TicTacToeState
    schema_version = 2

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        start: int | None = None,
        context: GameContext | None = None,
    ) -> TicTacToeState:
        del bet, start, context
        if len(players) != 2:
            raise InvalidMove("That is the wrong number of players for Tic-Tac-Toe.")
        return TicTacToeState(board=[EMPTY] * CELLS, seed=seed)

    def act(
        self,
        state: TicTacToeState,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> TicTacToeState:
        del context
        if self._winner(state.board) is not None or EMPTY not in state.board:
            raise InvalidMove("The game is already over.")
        if seat != state.turn:
            raise NotYourTurn

        cell = self._cell(action)
        if state.board[cell] != EMPTY:
            raise InvalidMove("That cell is taken.")

        board = list(state.board)
        board[cell] = seat + 1
        return state.model_copy(update={"board": board, "turn": 1 - seat})

    def finish(self, state: TicTacToeState) -> Finish | None:
        winner = self._winner(state.board)
        if winner is not None:
            seats = {0: "loss", 1: "loss"}
            seats[winner] = "win"
        elif EMPTY not in state.board:
            seats = {0: "draw", 1: "draw"}
        else:
            return None
        return Finish(seats=seats, reason="complete")

    def public_text(self, state: TicTacToeState) -> str:
        if self._winner(state.board) is not None or EMPTY not in state.board:
            return "Game over."
        return f"{MARKS[state.turn + 1]} to move."

    def legal_actions(self, state: TicTacToeState, seat: int) -> list[str]:
        if self._winner(state.board) is not None:
            return []
        if seat != state.turn:
            return []
        return [f"place:{cell}" for cell, mark in enumerate(state.board) if mark == EMPTY]

    def _bot_cell(self, board: list[int], seed: str) -> int:
        """Win if possible, block if needed, otherwise a seeded random cell."""
        empty = [cell for cell, mark in enumerate(board) if mark == EMPTY]
        for mark in (NOUGHT, CROSS):
            for cell in empty:
                trial = list(board)
                trial[cell] = mark
                if self._winner(trial) == mark - 1:
                    return cell
        moves = CELLS - len(empty)
        return random.Random(f"{seed}:{moves}").choice(empty)

    @staticmethod
    def _cell(action: str) -> int:
        if not action.startswith("place:"):
            raise InvalidMove("Choose a cell.")
        try:
            cell = int(action.removeprefix("place:"))
        except ValueError:
            raise InvalidMove("Choose a cell.") from None
        if not 0 <= cell < CELLS:
            raise InvalidMove("Choose a cell from the board.")
        return cell

    @staticmethod
    def _winner(board: list[int]) -> int | None:
        for first, second, third in _LINES:
            mark = board[first]
            if mark != EMPTY and mark == board[second] == board[third]:
                return mark - 1
        return None


class SoloTicTacToeEngine(TicTacToeEngine):
    """One human against the seeded bot, free to play."""

    meta = GameMeta(
        kind="tictactoe_solo",
        name="Tic-Tac-Toe Solo",
        emoji="🤖",
        players=1,
        rated=False,
        wagering=False,
        dm=True,
        ttl_minutes=15,
    )
    schema_version = 2

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        start: int | None = None,
        context: GameContext | None = None,
    ) -> TicTacToeState:
        del context
        if len(players) != 1:
            raise InvalidMove("That is the wrong number of players for Tic-Tac-Toe.")
        if bet or start:
            raise InvalidMove("Solo Tic-Tac-Toe is free to play.")
        return TicTacToeState(board=[EMPTY] * CELLS, seed=seed)

    def act(
        self,
        state: TicTacToeState,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> TicTacToeState:
        state = super().act(state, seat, action, context=context)
        if self._winner(state.board) is None and EMPTY in state.board:
            # The human always opens, so a solo reply always hands the turn back.
            board = list(state.board)
            board[self._bot_cell(board, state.seed)] = NOUGHT
            state = state.model_copy(update={"board": board, "turn": 0})
        return state

    def finish(self, state: TicTacToeState) -> Finish | None:
        winner = self._winner(state.board)
        if winner is None:
            if EMPTY in state.board:
                return None
            seats = {0: "draw"}
        else:
            seats = {0: "win" if winner == 0 else "loss"}
        return Finish(seats=seats, reason="complete")

    def public_text(self, state: TicTacToeState) -> str:
        if self._winner(state.board) is not None or EMPTY not in state.board:
            return "Game over."
        return "Your move."
