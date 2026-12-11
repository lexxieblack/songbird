"""Pure Tic-Tac-Toe: nine cells, eight lines, and a fallible bot.

One engine class serves two kinds: the versus table (two humans) and the solo
table (one human against a bot). The bot is a pure function of the board and
the seed, so a restored game replays exactly.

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
    versus_payouts,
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
    # The payout contract only hands the engine a state, so the stake travels with it.
    bet: int = Field(default=0, ge=0)

    @field_validator("board")
    @classmethod
    def _valid_cells(cls, board: list[int]) -> list[int]:
        if any(cell not in MARKS for cell in board):
            raise ValueError("a cell must be empty or hold a mark")
        return board


class TicTacToeEngine(BaseEngine):
    state_model: type[BaseModel] = TicTacToeState
    schema_version = 1

    def __init__(self, *, solo: bool = False) -> None:
        self.solo = solo
        self.meta = GameMeta(
            kind="tictactoe_solo" if solo else "tictactoe",
            name="Tic-Tac-Toe Solo" if solo else "Tic-Tac-Toe",
            emoji="🤖" if solo else "❌",
            players=1 if solo else 2,
            rated=False,
            wagering=not solo,
            house=False,
            dm=True,
            min_bet=10,
            ttl_minutes=15 if solo else None,
            phase=2,
        )

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        context: GameContext | None = None,
    ) -> BaseModel:
        del context
        if len(players) != (1 if self.solo else 2):
            raise InvalidMove("That is the wrong number of players for Tic-Tac-Toe.")
        if self.solo and bet:
            raise InvalidMove("Solo Tic-Tac-Toe is free to play.")
        return TicTacToeState(board=[EMPTY] * CELLS, seed=seed, bet=0 if self.solo else bet)

    def act(
        self,
        state: BaseModel,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> BaseModel:
        del context
        if not isinstance(state, TicTacToeState):
            raise InvalidMove("Wrong state for Tic-Tac-Toe.")
        if self._winner(state.board) is not None or EMPTY not in state.board:
            raise InvalidMove("The game is already over.")
        if seat != state.turn:
            raise NotYourTurn

        cell = self._cell(action)
        if state.board[cell] != EMPTY:
            raise InvalidMove("That cell is taken.")

        board = list(state.board)
        board[cell] = seat + 1
        state = state.model_copy(update={"board": board, "turn": 1 - seat})

        if self.solo and self._winner(board) is None and EMPTY in board:
            # The human always opens, so a solo reply always hands the turn back.
            reply = list(board)
            reply[self._bot_cell(board, state.seed)] = NOUGHT
            state = state.model_copy(update={"board": reply, "turn": 0})

        return state

    def finish(self, state: BaseModel) -> Finish | None:
        if not isinstance(state, TicTacToeState):
            raise InvalidMove("Wrong state for Tic-Tac-Toe.")

        winner = self._winner(state.board)
        if winner is None:
            if EMPTY in state.board:
                return None
            seats = {0: "draw"} if self.solo else {0: "draw", 1: "draw"}
        elif self.solo:
            seats = {0: "win" if winner == 0 else "loss"}
        else:
            seats = {0: "loss", 1: "loss"}
            seats[winner] = "win"

        payouts = {0: 0} if self.solo else versus_payouts(seats, {0: state.bet, 1: state.bet})
        return Finish(seats=seats, payouts=payouts, reason="complete")

    def public_text(self, state: BaseModel) -> str:
        if not isinstance(state, TicTacToeState):
            raise InvalidMove("Wrong state for Tic-Tac-Toe.")

        winner = self._winner(state.board)
        if winner is not None:
            return f"{MARKS[winner + 1]} wins."
        if EMPTY not in state.board:
            return "The board is full. It is a draw."
        if self.solo:
            return "Your move."
        return f"{MARKS[state.turn + 1]} to move."

    def legal_actions(self, state: BaseModel, seat: int) -> list[str]:
        if not isinstance(state, TicTacToeState) or self._winner(state.board) is not None:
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
