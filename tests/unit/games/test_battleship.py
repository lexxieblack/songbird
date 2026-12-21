"""Battleship rules: fleet placement, hits and misses, redaction, and payouts."""

from datetime import UTC, datetime, timedelta

import pytest

from songbird.games.base import GameContext, InvalidMove, NotYourTurn
from songbird.games.battleship import (
    CELLS,
    FLEET,
    HIT,
    MISS,
    PLACEMENT_MINUTES,
    SHIP,
    SIZE,
    SUNK,
    UNKNOWN,
    BattleshipEngine,
    BattleshipState,
    Ship,
    Side,
)
from songbird.utils.emojis import BLANK_BLOCK

ENGINE = BattleshipEngine()
SEED = "seat-seed"
START = datetime(2026, 1, 1, tzinfo=UTC)
DEADLINE = GameContext(now=START + timedelta(minutes=PLACEMENT_MINUTES + 1))


def play_state(seed: str = SEED, *, bet: int = 0) -> BattleshipState:
    state = ENGINE.initial([1, 2], seed=seed, bet=bet, context=GameContext(now=START))
    return state


def auto_act(state: BattleshipState) -> BattleshipState:
    return ENGINE.act(state, 0, "auto", context=DEADLINE)


def placed(seed: str = SEED, *, bet: int = 0) -> BattleshipState:
    return auto_act(play_state(seed, bet=bet))


def fire(state: BattleshipState, seat: int, cell: int) -> BattleshipState:
    return ENGINE.act(state, seat, f"fire:{cell}")


def miss_for(state: BattleshipState, seat: int) -> int:
    """A cell in the opponent's waters that holds no ship and has not been fired at."""
    shot = set(state.sides[seat].shots)
    return next(cell for cell in range(CELLS) if cell not in ship_cells(state, 1 - seat) and cell not in shot)


def win_for_seat_zero(state: BattleshipState) -> BattleshipState:
    snapshot = state
    for target in sorted(ship_cells(state, 1)):
        while snapshot.turn != 0:
            snapshot = fire(snapshot, 1, miss_for(snapshot, 1))
        snapshot = fire(snapshot, 0, target)
    return snapshot


def grid_cells(text: str) -> list[str]:
    """Parse the single grid out of a rendered board or target text."""
    lines = text.splitlines()
    header = next(index for index, line in enumerate(lines) if line.startswith(str(BLANK_BLOCK)))
    cells: list[str] = []
    for line in lines[header + 1 : header + 11]:
        cells.extend(line.split(" ")[1:])
    return cells


def private_cells(text: str) -> list[str]:
    cells: list[str] = []
    for line in text.splitlines()[1:11]:
        cells.extend(line.split(" ")[1:])
    return cells


def ship_cells(state: BattleshipState, seat: int) -> set[int]:
    return {cell for ship in state.sides[seat].ships for cell in ship.cells}


def test_initial_generates_two_valid_hidden_fleets() -> None:
    state = play_state()

    assert state.turn == 0
    assert [side.placed for side in state.sides] == [False, False]
    assert state.last_shot is None
    for seat in (0, 1):
        names = [ship.name for ship in state.sides[seat].ships]
        assert names == [name for name, _ in FLEET]
        assert all(len(ship.cells) == length for ship, (_, length) in zip(state.sides[seat].ships, FLEET, strict=True))


def test_initial_rejects_anything_but_two_players() -> None:
    with pytest.raises(InvalidMove):
        ENGINE.initial([1], seed=SEED, bet=0)


@pytest.mark.parametrize("seed", [f"seed-{index}" for index in range(50)])
def test_generated_fleets_are_valid_for_many_seeds(seed: str) -> None:
    state = play_state(seed)

    for side in state.sides:
        occupied: set[int] = set()
        for ship in side.ships:
            length = dict(FLEET)[ship.name]
            assert len(ship.cells) == length
            assert ship.cells == sorted(ship.cells)
            assert len(set(ship.cells)) == length
            assert all(0 <= cell < CELLS for cell in ship.cells)
            rows = {cell // SIZE for cell in ship.cells}
            columns = {cell % SIZE for cell in ship.cells}
            assert len(rows) == 1 or len(columns) == 1
            assert not (set(ship.cells) & occupied)
            for cell in ship.cells:
                row, column = divmod(cell, SIZE)
                for row_step in (-1, 0, 1):
                    for column_step in (-1, 0, 1):
                        neighbour_row, neighbour_column = row + row_step, column + column_step
                        if 0 <= neighbour_row < SIZE and 0 <= neighbour_column < SIZE:
                            assert neighbour_row * SIZE + neighbour_column not in occupied
            occupied.update(ship.cells)


def test_the_same_seed_gives_the_same_fleet() -> None:
    assert play_state().sides == play_state().sides


def test_a_shuffle_gives_a_different_fleet_and_keeps_it_valid() -> None:
    state = play_state()
    before = state.sides[0].ships

    shuffled = ENGINE.act(state, 0, "shuffle")

    assert shuffled.sides[0].ships != before
    assert [side.placed for side in shuffled.sides] == [False, False]
    assert all(ship.cells for ship in shuffled.sides[0].ships)


def test_confirm_places_only_that_seat() -> None:
    state = play_state()

    confirmed = ENGINE.act(state, 0, "confirm")

    assert [side.placed for side in confirmed.sides] == [True, False]
    assert confirmed.sides[0].ships == state.sides[0].ships


def test_confirm_rejects_an_incomplete_fleet() -> None:
    state = play_state().model_copy(update={"sides": [Side(), play_state().sides[1]]})

    with pytest.raises(InvalidMove, match="Every ship"):
        ENGINE.act(state, 0, "confirm")


def test_auto_confirms_every_unplaced_seat() -> None:
    state = play_state()

    auto = auto_act(state)

    assert [side.placed for side in auto.sides] == [True, True]
    assert [side.ships for side in auto.sides] == [side.ships for side in state.sides]


def test_auto_fills_an_empty_fleet_too() -> None:
    base = play_state()
    state = base.model_copy(update={"sides": [Side(), base.sides[1]]})

    auto = auto_act(state)

    assert [side.placed for side in auto.sides] == [True, True]
    assert {ship.name for ship in auto.sides[0].ships} == {name for name, _ in FLEET}


def test_auto_rejects_an_open_placement_window() -> None:
    with pytest.raises(InvalidMove, match="still open"):
        ENGINE.act(play_state(), 0, "auto", context=GameContext(now=START))


def test_auto_requires_a_clock() -> None:
    with pytest.raises(InvalidMove, match="still open"):
        ENGINE.act(play_state(), 0, "auto")


def test_placement_actions_are_rejected_once_placed() -> None:
    state = placed()

    with pytest.raises(InvalidMove, match="already"):
        ENGINE.act(state, 0, "shuffle")
    with pytest.raises(InvalidMove, match="already"):
        ENGINE.act(state, 0, "confirm")


def test_place_accepts_a_straight_ship_and_marks_a_full_fleet_ready() -> None:
    base = play_state()
    state = base.model_copy(update={"sides": [Side(), base.sides[1]]})

    for index, (name, length) in enumerate(FLEET):
        column = index * 2
        cells = ",".join(str(row * SIZE + column) for row in range(length))
        state = ENGINE.act(state, 0, f"place:{name}:{cells}")

    assert all(
        ship.cells == [row * SIZE + index * 2 for row in range(len(ship.cells))] for index, ship in enumerate(state.sides[0].ships)
    )
    assert [side.placed for side in state.sides] == [True, False]


def test_place_rejects_the_wrong_cell_count() -> None:
    state = play_state()

    with pytest.raises(InvalidMove, match="cells long"):
        ENGINE.act(state, 0, "place:destroyer:0,1,2")


def test_place_rejects_an_unbroken_requirement() -> None:
    state = play_state()

    with pytest.raises(InvalidMove, match="straight"):
        ENGINE.act(state, 0, "place:destroyer:0,5")


def test_place_rejects_overlap() -> None:
    state = play_state()
    cells = ",".join(str(cell) for cell in state.sides[0].ships[0].cells[:2])

    with pytest.raises(InvalidMove, match="overlaps"):
        ENGINE.act(state, 0, f"place:destroyer:{cells}")


def test_place_rejects_a_diagonal_neighbour() -> None:
    carrier = Ship(name="carrier", cells=[0, 1, 2, 3, 4])
    state = play_state().model_copy(update={"sides": [Side(ships=[carrier]), play_state().sides[1]]})

    # 11 is diagonal to the carrier's 0; 12 is its only other cell.
    with pytest.raises(InvalidMove, match="touch"):
        ENGINE.act(state, 0, "place:destroyer:11,12")


def test_place_rejects_cells_off_the_board() -> None:
    state = play_state()

    with pytest.raises(InvalidMove, match="off the board"):
        ENGINE.act(state, 0, "place:destroyer:0,100")


def test_placing_a_badly_named_ship_is_rejected() -> None:
    state = play_state()

    with pytest.raises(InvalidMove, match="Choose a ship"):
        ENGINE.act(state, 0, "place:tugboat:0,1")


def test_firing_before_both_fleets_are_placed_is_rejected() -> None:
    with pytest.raises(InvalidMove, match="placed"):
        ENGINE.act(play_state(), 0, "fire:0")


def test_an_out_of_turn_shot_is_rejected() -> None:
    with pytest.raises(NotYourTurn):
        ENGINE.act(placed(), 1, "fire:0")


def test_a_miss_marks_the_grid_and_flips_the_turn() -> None:
    state = placed()
    empty = miss_for(state, 0)

    after = fire(state, 0, empty)

    assert after.sides[0].shots == [empty]
    assert after.last_shot is not None
    assert after.last_shot.result == "miss"
    assert after.turn == 1


def test_a_hit_is_reported_and_the_turn_flips() -> None:
    state = placed()
    target = state.sides[1].ships[-1].cells[0]

    after = fire(state, 0, target)

    assert after.last_shot is not None
    assert after.last_shot.result == "hit"
    assert after.turn == 1


def test_sinking_a_ship_names_it() -> None:
    state = placed()
    destroyer = next(ship for ship in state.sides[1].ships if ship.name == "destroyer")

    after = fire(state, 0, destroyer.cells[0])
    after = fire(after, 1, miss_for(after, 1))
    after = fire(after, 0, destroyer.cells[1])

    assert after.last_shot is not None
    assert after.last_shot.result == "sunk"
    assert after.last_shot.ship == "destroyer"


def test_a_repeat_shot_is_rejected() -> None:
    state = placed()
    empty = miss_for(state, 0)

    after = fire(state, 0, empty)
    after = fire(after, 1, miss_for(after, 1))

    with pytest.raises(InvalidMove, match="already"):
        ENGINE.act(after, 0, f"fire:{empty}")


def test_sinking_the_whole_fleet_wins_and_pays_the_pot() -> None:
    snapshot = win_for_seat_zero(placed(bet=100))

    finish = ENGINE.finish(snapshot)
    assert finish is not None
    assert finish.seats == {0: "win", 1: "loss"}
    assert finish.payouts is None


def test_firing_after_a_win_is_rejected() -> None:
    snapshot = win_for_seat_zero(placed())

    with pytest.raises(InvalidMove, match="over"):
        ENGINE.act(snapshot, snapshot.turn, "fire:0")


def test_public_text_never_reveals_an_unhit_ship_cell() -> None:
    state = placed()

    for shooter in (0, 1):
        grid = grid_cells(ENGINE.target_text(state, shooter) or "")
        defender = 1 - shooter
        shots = set(state.sides[shooter].shots)
        for cell in ship_cells(state, defender):
            if cell not in shots:
                assert grid[cell] == UNKNOWN

    shot = fire(state, 0, miss_for(state, 0))
    grid = grid_cells(ENGINE.public_text(shot))
    for cell in ship_cells(shot, 0):
        if cell not in shot.sides[1].shots:
            assert grid[cell] == UNKNOWN


def test_public_text_shows_misses_hits_and_sunk_cells() -> None:
    state = placed()
    destroyer = next(ship for ship in state.sides[1].ships if ship.name == "destroyer")

    after = fire(state, 0, miss_for(state, 0))
    after = fire(after, 1, miss_for(after, 1))
    for cell in destroyer.cells:
        if after.turn != 0:
            after = fire(after, 1, miss_for(after, 1))
        after = fire(after, 0, cell)

    grid = grid_cells(ENGINE.target_text(after, 0) or "")

    assert grid[destroyer.cells[0]] == SUNK
    assert grid[destroyer.cells[1]] == SUNK
    assert MISS in grid


def test_private_text_shows_your_own_ships() -> None:
    state = placed()

    text = ENGINE.private_text(state, 1)

    assert text is not None
    cells = private_cells(text)
    assert all(cells[cell] == SHIP for cell in ship_cells(state, 1))
    assert all(cells[cell] == UNKNOWN for cell in ship_cells(state, 0) - ship_cells(state, 1))


def test_private_text_marks_your_ship_hits() -> None:
    state = placed()
    target = state.sides[0].ships[0].cells[0]

    after = fire(state, 0, miss_for(state, 0))
    after = fire(after, 1, target)
    text = ENGINE.private_text(after, 0)

    assert text is not None
    assert private_cells(text)[target] == HIT


def test_private_text_is_none_for_a_missing_seat() -> None:
    assert ENGINE.private_text(placed(), 5) is None


def test_legal_actions_cover_placement_then_firing() -> None:
    state = play_state()

    assert ENGINE.legal_actions(state, 0) == ["confirm", "shuffle"]

    after = auto_act(state)
    actions = ENGINE.legal_actions(after, 0)
    assert len(actions) == CELLS
    assert actions[0] == "fire:0"
    assert ENGINE.legal_actions(after, 1) == []

    shot = fire(after, 0, 0)
    shot = fire(shot, 1, 1)
    assert "fire:0" not in ENGINE.legal_actions(shot, 0)
    assert "fire:1" in ENGINE.legal_actions(shot, 0)


def test_state_round_trips_through_json() -> None:
    state = fire(placed(), 0, 0)

    restored = BattleshipState.model_validate(state.model_dump(mode="json"))

    assert restored == state


def test_state_rejects_the_wrong_number_of_sides() -> None:
    with pytest.raises(ValueError):
        BattleshipState(sides=[Side()])


def test_state_rejects_an_off_board_shot() -> None:
    with pytest.raises(ValueError):
        Side(shots=[CELLS])


def test_an_unknown_action_is_rejected() -> None:
    with pytest.raises(InvalidMove):
        ENGINE.act(play_state(), 0, "torpedo")


def test_placement_deadline_is_stored_at_start() -> None:
    now = datetime.now(UTC)
    state = ENGINE.initial([1, 2], seed=SEED, bet=0, context=GameContext(now=now))

    assert isinstance(state, BattleshipState)
    assert state.place_until == now + timedelta(minutes=5)
