"""Pure Hangman: one seeded word, six lives, and a gallows drawn in text.

No Discord, no clock, no randomness beyond the injected seed.
"""

import hashlib
from collections.abc import Sequence
from string import ascii_lowercase
from typing import Final

from pydantic import BaseModel, Field, field_validator

from songbird.games.base import BaseEngine, Finish, GameContext, GameMeta, InvalidMove, NotYourTurn

MIN_WORD: Final = 6
MAX_WORD: Final = 10
MAX_LIVES: Final = 6
VOWELS: Final = frozenset("aeiou")
ALPHABET: Final = tuple(ascii_lowercase)

# One frame per wrong guess: 0 is the empty gallows, 6 is the full figure.
_GALLOWS: Final = (
    (
        "  ┏━━━┓",
        "  ┃   ┃",
        "      ┃",
        "      ┃",
        "      ┃",
        "      ┃",
        "━━━━━━┻",
    ),
    (
        "  ┏━━━┓",
        "  ┃   ┃",
        "  O   ┃",
        "      ┃",
        "      ┃",
        "      ┃",
        "━━━━━━┻",
    ),
    (
        "  ┏━━━┓",
        "  ┃   ┃",
        "  O   ┃",
        "  |   ┃",
        "      ┃",
        "      ┃",
        "━━━━━━┻",
    ),
    (
        "  ┏━━━┓",
        "  ┃   ┃",
        "  O   ┃",
        " /|   ┃",
        "      ┃",
        "      ┃",
        "━━━━━━┻",
    ),
    (
        "  ┏━━━┓",
        "  ┃   ┃",
        "  O   ┃",
        " /|\\  ┃",
        "      ┃",
        "      ┃",
        "━━━━━━┻",
    ),
    (
        "  ┏━━━┓",
        "  ┃   ┃",
        "  O   ┃",
        " /|\\  ┃",
        " /    ┃",
        "      ┃",
        "━━━━━━┻",
    ),
    (
        "  ┏━━━┓",
        "  ┃   ┃",
        "  O   ┃",
        " /┃\\  ┃",
        " / \\  ┃",
        "      ┃",
        "━━━━━━┻",
    ),
)


class HangmanState(BaseModel):
    word: str
    guessed: list[str] = Field(default_factory=list)
    lives: int = Field(default=MAX_LIVES, ge=0, le=MAX_LIVES)
    seed: str = ""

    @field_validator("word")
    @classmethod
    def _valid_word(cls, word: str) -> str:
        if not MIN_WORD <= len(word) <= MAX_WORD or not word.isascii() or not word.isalpha() or not word.islower():
            raise ValueError("the word must be 6-10 lowercase letters")
        return word

    @field_validator("guessed")
    @classmethod
    def _valid_guesses(cls, guessed: list[str]) -> list[str]:
        if any(len(letter) != 1 or letter not in ALPHABET for letter in guessed):
            raise ValueError("guesses must be single lowercase letters")
        if len(set(guessed)) != len(guessed):
            raise ValueError("guesses must be unique")
        return guessed


def solved(state: HangmanState) -> bool:
    return set(state.word) <= set(state.guessed)


def wrong_letters(state: HangmanState) -> list[str]:
    return [letter for letter in state.guessed if letter not in state.word]


class HangmanEngine(BaseEngine):
    meta = GameMeta(
        kind="hangman",
        name="Hangman",
        emoji="🔤",
        players=1,
        rated=False,
        wagering=False,
        house=False,
        dm=True,
        ttl_minutes=60,
        phase=2,
    )
    state_model: type[BaseModel] = HangmanState
    schema_version = 1

    def __init__(self, words: Sequence[str]) -> None:
        usable = sorted(
            {
                word.strip().lower()
                for word in words
                if MIN_WORD <= len(word.strip()) <= MAX_WORD
                and word.strip().isascii()
                and word.strip().isalpha()
                and sum(letter in VOWELS for letter in word.strip()) >= 2
            }
        )
        if not usable:
            raise ValueError("Hangman needs at least one 6-10 letter word with two vowels")
        self.words: tuple[str, ...] = tuple(usable)

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        context: GameContext | None = None,
    ) -> BaseModel:
        del context
        if len(players) != 1:
            raise InvalidMove("Hangman is a single-player game.")
        if bet:
            raise InvalidMove("Hangman is free to play.")

        digest = hashlib.sha256(seed.encode()).digest()
        word = self.words[int.from_bytes(digest[:4], "big") % len(self.words)]
        return HangmanState(word=word, seed=seed)

    def act(
        self,
        state: BaseModel,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> BaseModel:
        del context
        if not isinstance(state, HangmanState):
            raise InvalidMove("Wrong state for Hangman.")
        if seat != 0:
            raise NotYourTurn
        if self.finish(state) is not None:
            raise InvalidMove("The game is already over.")

        letter = self._letter(action)
        if letter in state.guessed:
            raise InvalidMove("That letter has already been guessed.")

        lives = state.lives if letter in state.word else state.lives - 1
        return state.model_copy(update={"guessed": [*state.guessed, letter], "lives": lives})

    def finish(self, state: BaseModel) -> Finish | None:
        if not isinstance(state, HangmanState):
            raise InvalidMove("Wrong state for Hangman.")
        if solved(state):
            return Finish(seats={0: "win"}, payouts={0: 0}, reason="complete")
        if state.lives <= 0:
            return Finish(seats={0: "loss"}, payouts={0: 0}, reason="complete")
        return None

    def public_text(self, state: BaseModel) -> str:
        if not isinstance(state, HangmanState):
            raise InvalidMove("Wrong state for Hangman.")

        guessed = set(state.guessed)
        word = " ".join(letter.upper() if letter in guessed else "⬜" for letter in state.word)
        wrong = ", ".join(letter.upper() for letter in wrong_letters(state)) or "—"
        hearts = "❤️" * state.lives + "🖤" * (MAX_LIVES - state.lives)
        frame = _GALLOWS[MAX_LIVES - state.lives]

        lines = [
            f"**Word:** {word}",
            f"**Lives:** {hearts}",
            f"**Wrong:** {wrong}",
            "```",
            *frame,
            "```",
        ]
        if state.lives <= 0:
            lines.append(f"**The word was {state.word.upper()}.**")
        return "\n".join(lines)

    def legal_actions(self, state: BaseModel, seat: int) -> list[str]:
        if not isinstance(state, HangmanState) or seat != 0 or self.finish(state) is not None:
            return []
        guessed = set(state.guessed)
        return [f"guess:{letter}" for letter in ALPHABET if letter not in guessed]

    @staticmethod
    def _letter(action: str) -> str:
        if not action.startswith("guess:"):
            raise InvalidMove("Guess a single letter.")
        letter = action.removeprefix("guess:").strip().lower()
        if len(letter) != 1 or letter not in ALPHABET:
            raise InvalidMove("Guess a single letter.")
        return letter
