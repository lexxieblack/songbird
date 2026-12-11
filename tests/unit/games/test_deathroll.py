"""Deathroll rules: a seeded sequence, a shrinking ceiling, and the first 1."""

import hashlib
from typing import cast

import pytest

from songbird.games.base import InvalidMove, NotPlaying, NotYourTurn
from songbird.games.deathroll import (
    FREE_CEILING,
    MIN_START,
    DeathrollEngine,
    DeathrollState,
    Roll,
)

PAID = DeathrollEngine()
FREE = DeathrollEngine(free=True)


def _roll(seed: str, index: int, ceiling: int) -> int:
    digest = hashlib.sha256(f"{seed}:{index}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % ceiling + 1


def _paid(bet: int = 500, seed: str = "fixed") -> DeathrollState:
    return cast(DeathrollState, PAID.initial([7, 9], seed=seed, bet=bet))


def _to_finish(state: DeathrollState, engine: DeathrollEngine = PAID) -> DeathrollState:
    for _ in range(10_000):
        if engine.finish(state) is not None:
            return state
        state = cast(DeathrollState, engine.act(state, state.turn, "roll"))
    raise AssertionError("the game did not finish")


def test_a_fixed_seed_replays_the_same_sequence() -> None:
    first = _paid()
    second = _paid()

    for _ in range(5):
        first = cast(DeathrollState, PAID.act(first, first.turn, "roll"))
        second = cast(DeathrollState, PAID.act(second, second.turn, "roll"))

    assert [roll.value for roll in first.recent] == [roll.value for roll in second.recent]


def test_every_roll_stays_inside_the_current_ceiling() -> None:
    state = cast(DeathrollState, FREE.initial([7, 9], seed="range", bet=0))

    for _ in range(20):
        if FREE.finish(state) is not None:
            break
        before = state.last_roll
        state = cast(DeathrollState, FREE.act(state, state.turn, "roll"))
        assert 1 <= state.recent[-1].value <= before
        assert state.last_roll <= before


def test_the_first_roll_uses_the_wager_and_later_rolls_the_previous_value() -> None:
    state = _paid(bet=500, seed="ceilings")
    assert state.last_roll == 500

    state = cast(DeathrollState, PAID.act(state, 0, "roll"))
    value = state.recent[-1].value
    assert 1 <= value <= 500
    assert state.last_roll == (500 if value == 1 else value)


def test_rolling_one_ends_the_game_and_pays_the_pot() -> None:
    state = _to_finish(_paid(bet=500))
    finish = PAID.finish(state)

    assert finish is not None
    assert state.recent[-1].value == 1
    loser = state.recent[-1].seat
    assert finish.seats == {loser: "loss", 1 - loser: "win"}
    assert finish.payouts == {1 - loser: 1000}


def test_rolling_the_ceiling_is_legal_and_only_passes_the_turn() -> None:
    seed = next(candidate for candidate in (f"ceiling-{n}" for n in range(1000)) if _roll(candidate, 0, 2) == 2)
    state = _paid(bet=2, seed=seed)

    state = cast(DeathrollState, PAID.act(state, 0, "roll"))

    assert state.recent[-1].value == 2
    assert state.last_roll == 2
    assert state.turn == 1
    assert PAID.finish(state) is None


def test_off_turn_non_player_and_post_finish_rolls_are_rejected() -> None:
    state = _paid()
    before = state.model_dump()

    with pytest.raises(NotYourTurn):
        PAID.act(state, 1, "roll")
    with pytest.raises(NotPlaying):
        PAID.act(state, 2, "roll")
    assert state.model_dump() == before

    finished = _to_finish(state)
    before = finished.model_dump()
    loser = finished.recent[-1].seat
    with pytest.raises(InvalidMove):
        PAID.act(finished, 1 - loser, "roll")
    assert finished.model_dump() == before


def test_recent_is_capped_while_roll_count_keeps_growing() -> None:
    recent = [Roll(seat=roll % 2, value=100 - roll) for roll in range(10)]
    state = DeathrollState(last_roll=1000, roll_count=25, recent=recent, seed="long")

    state = cast(DeathrollState, FREE.act(state, 0, "roll"))

    assert len(state.recent) == 10
    assert state.roll_count == 26


def test_the_free_table_uses_the_chosen_ceiling_and_moves_no_money() -> None:
    state = cast(DeathrollState, FREE.initial([7, 9], seed="free", bet=500))
    assert state.last_roll == 500
    assert state.bet == 0

    default = cast(DeathrollState, FREE.initial([7, 9], seed="free", bet=0))
    assert default.last_roll == FREE_CEILING

    finish = FREE.finish(_to_finish(state, FREE))
    assert finish is not None
    winner = next(seat for seat, outcome in finish.seats.items() if outcome == "win")
    assert finish.payouts == {winner: 0}

    with pytest.raises(InvalidMove):
        FREE.initial([7, 9], seed="free", bet=MIN_START - 1)
    with pytest.raises(InvalidMove):
        PAID.initial([7, 9], seed="paid", bet=MIN_START - 1)
    with pytest.raises(InvalidMove):
        PAID.initial([7], seed="paid", bet=10)


def test_the_roll_history_is_one_value_per_line() -> None:
    state = cast(DeathrollState, PAID.act(_paid(), 0, "roll"))
    state = cast(DeathrollState, PAID.act(state, 1, "roll"))

    text = PAID.public_text(state)

    assert " → " not in text
    assert text.endswith("\n".join(f"-# {roll.value:,}" for roll in state.recent))


def test_state_round_trips_through_json() -> None:
    state = _paid()
    state = cast(DeathrollState, PAID.act(state, 0, "roll"))
    state = cast(DeathrollState, PAID.act(state, 1, "roll"))

    restored = DeathrollState.model_validate_json(state.model_dump_json())

    assert restored == state


def test_legal_actions_only_belong_to_the_seat_on_turn() -> None:
    state = _paid()

    assert PAID.legal_actions(state, 0) == ["roll"]
    assert PAID.legal_actions(state, 1) == []
    assert PAID.legal_actions(_to_finish(state), 0) == []
