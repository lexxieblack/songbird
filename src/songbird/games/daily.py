"""Pure rules for the daily transmission: answer selection and Wordle scoring."""

import hashlib
from collections.abc import Sequence
from datetime import date
from enum import StrEnum

WORD_LENGTH = 5

DAILY_KIND = "transmission"
DAILY_NAME = "Daily transmission"
DAILY_EMOJI = "📡"


class Letter(StrEnum):
    GREY = "grey"
    YELLOW = "yellow"
    GREEN = "green"

    @property
    def emoji(self) -> str:
        return _EMOJI[self]


_EMOJI: dict[Letter, str] = {Letter.GREY: "⬜", Letter.YELLOW: "🟨", Letter.GREEN: "🟩"}


def select_answer(day: date, answers: Sequence[str]) -> str:
    """Pick one answer for a UTC date, independent of the list's input order."""
    ordered = sorted(word.strip().lower() for word in answers)
    if not ordered:
        raise ValueError("the answer list is empty")

    digest = hashlib.sha256(day.isoformat().encode()).digest()
    return ordered[int.from_bytes(digest[:4], "big") % len(ordered)]


def score(guess: str, answer: str) -> list[Letter]:
    """Classic two-pass Wordle scoring, including duplicate letters."""
    guess = guess.strip().lower()
    answer = answer.strip().lower()
    if len(guess) != WORD_LENGTH or len(answer) != WORD_LENGTH:
        raise ValueError("guess and answer must both be five letters")
    if not guess.isalpha() or not answer.isalpha():
        raise ValueError("guess and answer must be letters")

    results = [Letter.GREY] * WORD_LENGTH
    remaining: list[str | None] = list(answer)

    for index, (guess_letter, answer_letter) in enumerate(zip(guess, answer, strict=True)):
        if guess_letter == answer_letter:
            results[index] = Letter.GREEN
            remaining[index] = None

    for index, guess_letter in enumerate(guess):
        if results[index] is Letter.GREEN:
            continue
        if guess_letter in remaining:
            results[index] = Letter.YELLOW
            remaining[remaining.index(guess_letter)] = None

    return results
