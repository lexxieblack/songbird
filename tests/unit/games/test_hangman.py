"""Hangman rules: selection, masking, lives, rejection, and both endings."""

from typing import cast

import pytest

from songbird.games.base import InvalidMove, NotYourTurn
from songbird.games.hangman import (
    MAX_LIVES,
    VOWELS,
    HangmanEngine,
    HangmanState,
    solved,
    wrong_letters,
)

WORDS = ("planet", "silver", "garden", "rocket", "letter", "orange")
ENGINE = HangmanEngine(WORDS)


def _state(word: str = "planet", *, guessed: list[str] | None = None, lives: int = MAX_LIVES) -> HangmanState:
    return HangmanState(word=word, guessed=guessed or [], lives=lives)


def _guess(state: HangmanState, letter: str, engine: HangmanEngine = ENGINE) -> HangmanState:
    return cast(HangmanState, engine.act(state, 0, f"guess:{letter}"))


def test_initial_picks_a_word_that_respects_the_rules() -> None:
    state = cast(HangmanState, ENGINE.initial([7], seed="seed", bet=0))

    assert 6 <= len(state.word) <= 10
    assert len(set(state.word) & VOWELS) >= 2
    assert state.word in WORDS
    assert state.guessed == []
    assert state.lives == MAX_LIVES


def test_initial_is_deterministic_and_order_independent() -> None:
    first = cast(HangmanState, ENGINE.initial([7], seed="same-seed", bet=0))
    second = cast(HangmanState, ENGINE.initial([7], seed="same-seed", bet=0))
    reversed_engine = HangmanEngine(tuple(reversed(WORDS)))
    third = cast(HangmanState, reversed_engine.initial([7], seed="same-seed", bet=0))

    assert first.word == second.word == third.word


def test_initial_rejects_the_wrong_player_count() -> None:
    with pytest.raises(InvalidMove, match="single-player"):
        ENGINE.initial([7, 8], seed="seed", bet=0)


def test_initial_refuses_a_stake() -> None:
    with pytest.raises(InvalidMove, match="free"):
        ENGINE.initial([7], seed="seed", bet=10)


def test_constructor_drops_words_that_break_the_rules() -> None:
    engine = HangmanEngine(["crane", "rhythm", "PLANET", "planet", "abandoned"])

    assert engine.words == ("abandoned", "planet")


def test_constructor_fails_fast_when_no_word_is_usable() -> None:
    with pytest.raises(ValueError, match="two vowels"):
        HangmanEngine(["crane", "rhythm"])


def test_public_text_masks_only_unguessed_positions() -> None:
    state = _guess(_guess(_state(), "p"), "x")

    text = ENGINE.public_text(state)

    assert "**Word:** P ⬜ ⬜ ⬜ ⬜ ⬜" in text
    assert "**Wrong:** X" in text
    assert state.lives == MAX_LIVES - 1


def test_a_correct_letter_does_not_cost_a_life() -> None:
    state = _guess(_state(), "p")

    assert state.lives == MAX_LIVES
    assert state.guessed == ["p"]


def test_a_repeated_guess_is_rejected_without_costing_a_life() -> None:
    state = _guess(_state(), "x")

    with pytest.raises(InvalidMove, match="already been guessed"):
        _guess(state, "x")

    assert state.lives == MAX_LIVES - 1


@pytest.mark.parametrize("action", ["", "guess", "guess:", "guess:ab", "guess:1", "guess:!", "guess: ", "place:0"])
def test_a_non_letter_action_is_rejected(action: str) -> None:
    with pytest.raises(InvalidMove):
        ENGINE.act(_state(), 0, action)


def test_acting_out_of_seat_is_rejected() -> None:
    with pytest.raises(NotYourTurn):
        ENGINE.act(_state(), 1, "guess:p")


def test_six_misses_lose_the_game() -> None:
    state = _state()
    for letter in "zxqjv":
        state = _guess(state, letter)
        assert ENGINE.finish(state) is None

    state = _guess(state, "k")
    finish = ENGINE.finish(state)

    assert state.lives == 0
    assert finish is not None
    assert finish.seats == {0: "loss"}
    assert finish.payouts == {0: 0}
    assert "**The word was PLANET.**" in ENGINE.public_text(state)
    with pytest.raises(InvalidMove, match="over"):
        _guess(state, "p")


def test_a_full_reveal_wins_the_game() -> None:
    state = _state()
    for letter in "planet":
        state = _guess(state, letter)

    finish = ENGINE.finish(state)

    assert solved(state)
    assert finish is not None
    assert finish.seats == {0: "win"}
    assert finish.payouts == {0: 0}
    assert set(ENGINE.legal_actions(state, 0)) == set()


def test_every_occurrence_of_a_repeated_letter_is_revealed() -> None:
    state = _guess(_state("letter"), "t")

    assert "**Word:** ⬜ ⬜ T T ⬜ ⬜" in ENGINE.public_text(state)
    assert state.lives == MAX_LIVES

    state = _guess(state, "e")
    assert "**Word:** ⬜ E T T E ⬜" in ENGINE.public_text(state)


def test_legal_actions_are_the_unused_letters() -> None:
    state = _guess(_guess(_state(), "p"), "x")

    legal = ENGINE.legal_actions(state, 0)

    assert len(legal) == 24
    assert "guess:p" not in legal
    assert "guess:x" not in legal
    assert "guess:a" in legal


def test_wrong_letters_keep_the_guess_order() -> None:
    state = _guess(_guess(_guess(_state(), "z"), "p"), "x")

    assert wrong_letters(state) == ["z", "x"]


def test_state_round_trips_through_json() -> None:
    state = _guess(_state(), "x")

    assert HangmanState.model_validate(state.model_dump(mode="json")) == state
