"""Pure Battleship: secret fleets, alternating shots, and provable redaction.

No Discord, no clock, no randomness at play time. Fleets are generated once
from the seed, and every coordinate the public grid reveals came from a shot.
"""

from collections.abc import Iterator, Mapping
from datetime import datetime, timedelta
from random import Random
from typing import Final, Literal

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
from songbird.utils.emojis import BLANK_BLOCK

SIZE: Final = 10
CELLS: Final = SIZE * SIZE
FLEET: Final = (
    ("carrier", 5),
    ("battleship", 4),
    ("cruiser", 3),
    ("submarine", 3),
    ("destroyer", 2),
)
_LENGTHS: Final[dict[str, int]] = dict(FLEET)
PLACEMENT_MINUTES: Final = 5

UNKNOWN: Final = "⬜"
MISS: Final = "💦"
HIT: Final = "💥"
SUNK: Final = "☠️"
SHIP: Final = "🚢"

COLUMNS: Final = tuple(chr(0x1F1E6 + index) for index in range(SIZE))
ROWS: Final = ("1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟")
_COLOURS: Final = ("🔴", "🟡")


class Ship(BaseModel):
    name: str
    cells: list[int] = Field(min_length=2, max_length=5)

    @field_validator("cells")
    @classmethod
    def _valid_cells(cls, cells: list[int]) -> list[int]:
        if any(not 0 <= cell < CELLS for cell in cells) or len(set(cells)) != len(cells):
            raise ValueError("a ship needs unique in-range cells")
        return cells


class Side(BaseModel):
    ships: list[Ship] = Field(default_factory=list)
    shots: list[int] = Field(default_factory=list)

    @field_validator("shots")
    @classmethod
    def _valid_shots(cls, shots: list[int]) -> list[int]:
        if any(not 0 <= cell < CELLS for cell in shots):
            raise ValueError("a shot must be on the board")
        return sorted(set(shots))


class Shot(BaseModel):
    seat: int = Field(ge=0, le=1)
    cell: int = Field(ge=0, lt=CELLS)
    result: Literal["miss", "hit", "sunk"]
    ship: str | None = None


class BattleshipState(BaseModel):
    sides: list[Side] = Field(min_length=2, max_length=2)
    turn: int = Field(default=0, ge=0, le=1)
    seed: str = ""
    placed: list[bool] = Field(default_factory=lambda: [False, False], min_length=2, max_length=2)
    rolls: list[int] = Field(default_factory=lambda: [0, 0], min_length=2, max_length=2)
    # The payout contract only hands the engine a state, so the stake travels with it.
    bet: int = Field(default=0, ge=0)
    # Set at start from the call-time clock; None in tests and direct states.
    place_until: datetime | None = None
    last_shot: Shot | None = None


def _neighbours(cell: int) -> Iterator[int]:
    """Every cell touching this one, diagonals included."""
    row, column = divmod(cell, SIZE)
    for row_step in (-1, 0, 1):
        for column_step in (-1, 0, 1):
            if row_step == 0 and column_step == 0:
                continue
            if 0 <= row + row_step < SIZE and 0 <= column + column_step < SIZE:
                yield (row + row_step) * SIZE + column + column_step


class BattleshipEngine(BaseEngine):
    meta = GameMeta(
        kind="battleship",
        name="Battleship",
        emoji="🚢",
        players=2,
        rated=True,
        wagering=True,
        dm=True,
        phase=1,
    )
    state_model: type[BaseModel] = BattleshipState
    schema_version = 1

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        context: GameContext | None = None,
    ) -> BaseModel:
        if len(players) != 2:
            raise InvalidMove("Battleship needs two players.")

        now = context.now if context is not None else None
        place_until = now + timedelta(minutes=PLACEMENT_MINUTES) if now is not None else None
        sides = [Side(ships=self._fleet(seed, seat)) for seat in range(2)]
        return BattleshipState(sides=sides, seed=seed, bet=bet, place_until=place_until)

    def act(
        self,
        state: BaseModel,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> BaseModel:
        del context
        if not isinstance(state, BattleshipState):
            raise InvalidMove("Wrong state for Battleship.")
        if seat not in (0, 1):
            raise InvalidMove("That seat does not exist.")
        if self._winner(state) is not None:
            raise InvalidMove("The game is already over.")

        if action == "auto":
            return self._auto(state)
        if action == "confirm":
            return self._confirm(state, seat)
        if action == "shuffle":
            return self._shuffle(state, seat)
        if action.startswith("place:"):
            return self._place(state, seat, action)
        if action.startswith("fire:"):
            return self._fire(state, seat, action)
        raise InvalidMove("Place your fleet or fire at a cell.")

    def finish(self, state: BaseModel) -> Finish | None:
        if not isinstance(state, BattleshipState):
            raise InvalidMove("Wrong state for Battleship.")

        winner = self._winner(state)
        if winner is None:
            return None

        seats = {0: "loss", 1: "loss"}
        seats[winner] = "win"
        return Finish(
            seats=seats,
            payouts=versus_payouts(seats, {0: state.bet, 1: state.bet}),
            reason="complete",
        )

    def public_text(self, state: BaseModel, *, status: bool = True, names: Mapping[int, str] | None = None) -> str:
        if not isinstance(state, BattleshipState):
            raise InvalidMove("Wrong state for Battleship.")

        turn = state.turn
        lines = [f"🎯 {_COLOURS[turn]} is firing at {_COLOURS[1 - turn]}"]
        lines.extend(self._grid_lines(self._public_cells(state, 1 - turn)))
        if status:
            lines.append("")
            lines.append(f"**{self.status_text(state, names=names)}**")
        return "\n".join(lines)

    def target_text(
        self,
        state: BaseModel,
        seat: int,
        *,
        status: bool = True,
        names: Mapping[int, str] | None = None,
    ) -> str | None:
        """One seat's own target grid, for a DM board nobody else can see."""
        if not isinstance(state, BattleshipState) or seat not in (0, 1):
            return None

        lines = [f"🎯 Your target: {_COLOURS[1 - seat]}"]
        lines.extend(self._grid_lines(self._public_cells(state, 1 - seat)))
        if status:
            lines.append("")
            lines.append(f"**{self.status_text(state, names=names)}**")
        return "\n".join(lines)

    def private_text(self, state: BaseModel, seat: int) -> str | None:
        if not isinstance(state, BattleshipState) or seat not in (0, 1):
            return None

        lines = [f"{str(BLANK_BLOCK)} {' '.join(COLUMNS)}"]
        cells = self._private_cells(state, seat)
        for row in range(SIZE):
            lines.append(f"{ROWS[row]} " + " ".join(cells[row * SIZE : (row + 1) * SIZE]))

        sunk = self._sunk_ships(state, seat)
        fleet = " · ".join(
            f"{ship.name.title()} {len(ship.cells)} {'☠️' if ship.name in sunk else '🚢'}" for ship in state.sides[seat].ships
        )
        lines.append("")
        lines.append("**Your fleet**")
        lines.append(f"-# {fleet}")
        return "\n".join(lines)

    @staticmethod
    def _grid_lines(cells: list[str]) -> list[str]:
        lines = [f"{str(BLANK_BLOCK)} {' '.join(COLUMNS)}"]
        for index in range(SIZE):
            lines.append(f"{ROWS[index]} " + " ".join(cells[index * SIZE : (index + 1) * SIZE]))
        return lines

    def legal_actions(self, state: BaseModel, seat: int) -> list[str]:
        if not isinstance(state, BattleshipState) or self._winner(state) is not None:
            return []
        if not all(state.placed):
            return [] if state.placed[seat] else ["confirm", "shuffle"]
        if seat != state.turn:
            return []
        return [f"fire:{cell}" for cell in range(CELLS) if cell not in state.sides[seat].shots]

    def _auto(self, state: BattleshipState) -> BattleshipState:
        """The deadline path: accept every fleet that is still unconfirmed."""
        sides = list(state.sides)
        placed = list(state.placed)
        for seat, side in enumerate(sides):
            if placed[seat]:
                continue
            ships = side.ships if self._complete(side) else self._fleet(state.seed, seat, state.rolls[seat])
            sides[seat] = side.model_copy(update={"ships": ships})
            placed[seat] = True
        return state.model_copy(update={"sides": sides, "placed": placed})

    def _confirm(self, state: BattleshipState, seat: int) -> BattleshipState:
        if state.placed[seat]:
            raise InvalidMove("Your fleet is already placed.")
        side = state.sides[seat]
        if not self._complete(side):
            raise InvalidMove("Every ship must be placed before you confirm.")

        placed = list(state.placed)
        placed[seat] = True
        return state.model_copy(update={"placed": placed})

    def _shuffle(self, state: BattleshipState, seat: int) -> BattleshipState:
        if state.placed[seat]:
            raise InvalidMove("Your fleet is already placed.")

        rolls = list(state.rolls)
        rolls[seat] += 1
        sides = list(state.sides)
        sides[seat] = Side(ships=self._fleet(state.seed, seat, rolls[seat]), shots=sides[seat].shots)
        return state.model_copy(update={"sides": sides, "rolls": rolls})

    def _place(self, state: BattleshipState, seat: int, action: str) -> BattleshipState:
        if state.placed[seat]:
            raise InvalidMove("Your fleet is already placed.")

        name, separator, raw = action.removeprefix("place:").partition(":")
        if not separator or name not in _LENGTHS:
            raise InvalidMove("Choose a ship to place.")

        parts = raw.split(",")
        if not raw or any(not part.isdigit() for part in parts):
            raise InvalidMove("Give the ship's cells as board positions.")
        cells = sorted(int(part) for part in parts)
        length = _LENGTHS[name]
        if len(cells) != length:
            raise InvalidMove(f"The {name} is {length} cells long.")
        if any(not 0 <= cell < CELLS for cell in cells):
            raise InvalidMove("Those cells are off the board.")
        if not self._straight(cells):
            raise InvalidMove("A ship must be straight and unbroken.")

        others = [cell for ship in state.sides[seat].ships if ship.name != name for cell in ship.cells]
        if any(cell in others for cell in cells):
            raise InvalidMove("That ship overlaps another.")
        if any(neighbour in others for cell in cells for neighbour in _neighbours(cell)):
            raise InvalidMove("Ships cannot touch, even diagonally.")

        ships = [ship for ship in state.sides[seat].ships if ship.name != name]
        ships.append(Ship(name=name, cells=cells))
        ships.sort(key=lambda ship: [fleet_name for fleet_name, _ in FLEET].index(ship.name))

        sides = list(state.sides)
        sides[seat] = state.sides[seat].model_copy(update={"ships": ships})
        placed = list(state.placed)
        placed[seat] = self._complete(sides[seat])
        return state.model_copy(update={"sides": sides, "placed": placed})

    def _fire(self, state: BattleshipState, seat: int, action: str) -> BattleshipState:
        if not all(state.placed):
            raise InvalidMove("Both fleets must be placed before anyone fires.")
        if seat != state.turn:
            raise NotYourTurn

        raw = action.removeprefix("fire:")
        if not raw.isdigit():
            raise InvalidMove("Choose a cell to fire at.")
        cell = int(raw)
        if not 0 <= cell < CELLS:
            raise InvalidMove("That cell is off the board.")
        if cell in state.sides[seat].shots:
            raise InvalidMove("That cell has already been fired at.")

        target = state.sides[1 - seat]
        ship = next((candidate for candidate in target.ships if cell in candidate.cells), None)
        shots = sorted([*state.sides[seat].shots, cell])

        if ship is None:
            result: Literal["miss", "hit", "sunk"] = "miss"
            sunk_ship = None
        elif all(part in shots for part in ship.cells):
            result = "sunk"
            sunk_ship = ship.name
        else:
            result = "hit"
            sunk_ship = None

        sides = list(state.sides)
        sides[seat] = state.sides[seat].model_copy(update={"shots": shots})
        return state.model_copy(
            update={
                "sides": sides,
                "turn": 1 - seat,
                "last_shot": Shot(seat=seat, cell=cell, result=result, ship=sunk_ship),
            }
        )

    def _winner(self, state: BattleshipState) -> int | None:
        for seat, side in enumerate(state.sides):
            if not self._complete(side):
                continue
            shots = set(state.sides[1 - seat].shots)
            if all(cell in shots for ship in side.ships for cell in ship.cells):
                return 1 - seat
        return None

    @staticmethod
    def _complete(side: Side) -> bool:
        return {ship.name for ship in side.ships} == set(_LENGTHS)

    @staticmethod
    def _straight(cells: list[int]) -> bool:
        rows = {cell // SIZE for cell in cells}
        columns = {cell % SIZE for cell in cells}
        if len(rows) == 1:
            return cells == list(range(cells[0], cells[0] + len(cells)))
        if len(columns) == 1:
            return cells == list(range(cells[0], cells[0] + len(cells) * SIZE, SIZE))
        return False

    def _fleet(self, seed: str, seat: int, roll: int = 0) -> list[Ship]:
        """Place the largest ship first and never let two touch, diagonals included."""
        rng = Random(f"{seed}:{seat}:{roll}")
        occupied: set[int] = set()
        ships: list[Ship] = []
        for name, length in FLEET:
            cells = None
            for _ in range(200):
                candidate = self._random_ship(rng, length)
                if self._fits(candidate, occupied):
                    cells = candidate
                    break
            if cells is None:
                cells = self._scan_ship(length, occupied)
            if cells is None:
                raise InvalidMove("That fleet cannot be placed.")
            ships.append(Ship(name=name, cells=cells))
            occupied.update(cells)
        return ships

    @staticmethod
    def _random_ship(rng: Random, length: int) -> list[int]:
        if rng.random() < 0.5:
            row = rng.randrange(SIZE)
            start = rng.randrange(SIZE - length + 1)
            return [row * SIZE + start + offset for offset in range(length)]
        column = rng.randrange(SIZE)
        start = rng.randrange(SIZE - length + 1)
        return [(start + offset) * SIZE + column for offset in range(length)]

    @staticmethod
    def _fits(cells: list[int], occupied: set[int]) -> bool:
        return all(cell not in occupied and not any(neighbour in occupied for neighbour in _neighbours(cell)) for cell in cells)

    def _scan_ship(self, length: int, occupied: set[int]) -> list[int] | None:
        """Deterministic first fit for the rare case a random run keeps failing."""
        for horizontal in (True, False):
            for row in range(SIZE):
                for column in range(SIZE):
                    if horizontal:
                        candidate = [row * SIZE + column + offset for offset in range(length) if column + offset < SIZE]
                    else:
                        candidate = [(row + offset) * SIZE + column for offset in range(length) if row + offset < SIZE]
                    if len(candidate) == length and self._fits(candidate, occupied):
                        return candidate
        return None

    @staticmethod
    def _sunk_ships(state: BattleshipState, seat: int) -> set[str]:
        shots = set(state.sides[1 - seat].shots)
        return {ship.name for ship in state.sides[seat].ships if all(cell in shots for cell in ship.cells)}

    def _public_cells(self, state: BattleshipState, seat: int) -> list[str]:
        """Only fired-at cells are ever anything but unknown, so redaction holds by construction."""
        if not all(state.placed):
            return [UNKNOWN] * CELLS

        shots = set(state.sides[1 - seat].shots)
        ship_at = {cell: ship.name for ship in state.sides[seat].ships for cell in ship.cells}
        sunk = self._sunk_ships(state, seat)
        cells: list[str] = []
        for cell in range(CELLS):
            if cell not in shots:
                cells.append(UNKNOWN)
            elif cell not in ship_at:
                cells.append(MISS)
            elif ship_at[cell] in sunk:
                cells.append(SUNK)
            else:
                cells.append(HIT)
        return cells

    def _private_cells(self, state: BattleshipState, seat: int) -> list[str]:
        shots = set(state.sides[1 - seat].shots)
        ship_at = {cell: ship.name for ship in state.sides[seat].ships for cell in ship.cells}
        sunk = self._sunk_ships(state, seat)
        cells: list[str] = []
        for cell in range(CELLS):
            if cell in ship_at:
                if cell not in shots:
                    cells.append(SHIP)
                elif ship_at[cell] in sunk:
                    cells.append(SUNK)
                else:
                    cells.append(HIT)
            elif cell in shots:
                cells.append(MISS)
            else:
                cells.append(UNKNOWN)
        return cells

    def status_text(self, state: BattleshipState, *, names: Mapping[int, str] | None = None) -> str:
        winner = self._winner(state)
        if winner is not None:
            return f"{_COLOURS[winner]} wins."
        if not all(state.placed):
            waiting = " ".join(_COLOURS[seat] for seat, done in enumerate(state.placed) if not done)
            return f"Fleets are being placed. Waiting on {waiting}."

        parts: list[str] = []
        if state.last_shot is not None:
            shot = state.last_shot
            where = f"{chr(65 + shot.cell % SIZE)}{shot.cell // SIZE + 1}"
            colour = _COLOURS[shot.seat]
            if shot.result == "sunk":
                parts.append(f"{colour} fired at {where}: sank the {shot.ship}.")
            else:
                parts.append(f"{colour} fired at {where}: {shot.result}.")
        turn_name = (names or {}).get(state.turn, _COLOURS[state.turn])
        parts.append(f"{turn_name} to fire.")
        return " ".join(parts)
