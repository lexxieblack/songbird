"""Pure Connect 4: gravity, alternating turns, and four-in-a-row.

No Discord, no clock, no randomness. The board is row-major with row 0 at the
top, so gravity always drops towards the highest row index.
"""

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

ROWS: Final = 6
COLUMNS: Final = 7
CELLS: Final = ROWS * COLUMNS

EMPTY: Final = 0
RED: Final = 1
YELLOW: Final = 2

_DISCS: Final = {EMPTY: "⚪", RED: "🔴", YELLOW: "🟡"}
_LINES: Final = ((0, 1), (1, 0), (1, 1), (1, -1))


class Connect4State(BaseModel):
    board: list[int] = Field(min_length=CELLS, max_length=CELLS)
    turn: int = Field(default=0, ge=0, le=1)
    winner: int | None = Field(default=None, ge=0, le=1)
    seed: str = ""
    # The payout contract only hands the engine a state, so the stake travels with it.
    bet: int = Field(default=0, ge=0)

    @field_validator("board")
    @classmethod
    def _valid_cells(cls, board: list[int]) -> list[int]:
        if any(cell not in _DISCS for cell in board):
            raise ValueError("a cell must be empty or hold a disc")
        return board


class Connect4Engine(BaseEngine):
    meta = GameMeta(
        kind="connect4",
        name="Connect 4",
        emoji="🔴",
        players=2,
        rated=True,
        wagering=True,
        dm=True,
        phase=1,
    )
    state_model: type[BaseModel] = Connect4State
    schema_version = 1

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        context: GameContext | None = None,
    ) -> BaseModel:
        del context
        if len(players) != 2:
            raise InvalidMove("Connect 4 needs two players.")
        return Connect4State(board=[EMPTY] * CELLS, seed=seed, bet=bet)

    def act(
        self,
        state: BaseModel,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> BaseModel:
        del context
        if not isinstance(state, Connect4State):
            raise InvalidMove("Wrong state for Connect 4.")
        if state.winner is not None or EMPTY not in state.board:
            raise InvalidMove("The game is already over.")
        if seat != state.turn:
            raise NotYourTurn

        column = self._column(action)
        row = self._drop_row(state.board, column)
        if row is None:
            raise InvalidMove("That column is full.")

        disc = seat + 1
        board = list(state.board)
        board[row * COLUMNS + column] = disc
        won = self._has_line(board, row, column, disc)
        return state.model_copy(
            update={
                "board": board,
                "turn": 1 - seat,
                "winner": seat if won else None,
            }
        )

    def finish(self, state: BaseModel) -> Finish | None:
        if not isinstance(state, Connect4State):
            raise InvalidMove("Wrong state for Connect 4.")

        if state.winner is not None:
            seats = {0: "loss", 1: "loss"}
            seats[state.winner] = "win"
        elif EMPTY not in state.board:
            seats = {0: "draw", 1: "draw"}
        else:
            return None

        return Finish(
            seats=seats,
            payouts=versus_payouts(seats, {0: state.bet, 1: state.bet}),
            reason="complete",
        )

    def public_text(self, state: BaseModel, *, status: bool = True) -> str:
        if not isinstance(state, Connect4State):
            raise InvalidMove("Wrong state for Connect 4.")

        rows = ["".join(_DISCS[cell] for cell in state.board[start : start + COLUMNS]) for start in range(0, CELLS, COLUMNS)]
        if state.winner is not None:
            headline = f"{_DISCS[state.winner + 1]} wins."
        elif EMPTY not in state.board:
            headline = "The board is full. It is a draw."
        else:
            headline = f"{_DISCS[state.turn + 1]} to move."
        grid = "1️⃣2️⃣3️⃣4️⃣5️⃣6️⃣7️⃣\n" + "\n".join(rows)
        return f"{grid}\n\n**{headline}**" if status else grid

    def legal_actions(self, state: BaseModel, seat: int) -> list[str]:
        if not isinstance(state, Connect4State) or state.winner is not None:
            return []
        if seat != state.turn:
            return []
        return [f"drop:{column}" for column in range(COLUMNS) if self._drop_row(state.board, column) is not None]

    @staticmethod
    def _column(action: str) -> int:
        if not action.startswith("drop:"):
            raise InvalidMove("Choose a column.")
        try:
            column = int(action.removeprefix("drop:"))
        except ValueError:
            raise InvalidMove("Choose a column.") from None
        if not 0 <= column < COLUMNS:
            raise InvalidMove("Choose a column from 1 to 7.")
        return column

    @staticmethod
    def _drop_row(board: list[int], column: int) -> int | None:
        for row in range(ROWS - 1, -1, -1):
            if board[row * COLUMNS + column] == EMPTY:
                return row
        return None

    @staticmethod
    def _has_line(board: list[int], row: int, column: int, disc: int) -> bool:
        """Walk both ways from the dropped disc on each axis and count the run."""
        for row_step, column_step in _LINES:
            count = 1
            for direction in (1, -1):
                current_row = row + row_step * direction
                current_column = column + column_step * direction
                while (
                    0 <= current_row < ROWS
                    and 0 <= current_column < COLUMNS
                    and board[current_row * COLUMNS + current_column] == disc
                ):
                    count += 1
                    current_row += row_step * direction
                    current_column += column_step * direction
            if count >= 4:
                return True
        return False
