"""Pure Deathroll: two players, a shrinking ceiling, and the first 1 loses.

The seed fixes the whole roll sequence at ``initial``. One engine class serves
the paid table (the wager is the ceiling) and the free table (an injected start).
"""

import hashlib
from typing import Final

from pydantic import BaseModel, Field

from songbird.games.base import (
    BaseEngine,
    Finish,
    GameContext,
    GameMeta,
    InvalidMove,
    NotPlaying,
    NotYourTurn,
)

RECENT_LIMIT: Final = 10
FREE_CEILING: Final = 1_000_000
MIN_START: Final = 2


class Roll(BaseModel):
    seat: int = Field(ge=0, le=1)
    value: int = Field(ge=1)


class DeathrollState(BaseModel):
    last_roll: int = Field(ge=1)
    turn: int = Field(default=0, ge=0, le=1)
    # Monotonic, so trimming ``recent`` never rewinds the seed index.
    roll_count: int = Field(default=0, ge=0)
    recent: list[Roll] = Field(default_factory=list, max_length=RECENT_LIMIT)
    seed: str = ""


class DeathrollEngine(BaseEngine[DeathrollState]):
    state_model = DeathrollState
    schema_version = 2

    def __init__(self, *, free: bool = False) -> None:
        self.free = free
        self.meta = GameMeta(
            kind="deathroll_free" if free else "deathroll",
            name="Deathroll (Free)" if free else "Deathroll",
            emoji="🎲" if free else "💀",
            players=2,
            rated=False,
            wagering=not free,
            house=False,
            dm=True,
            requires_bet=not free,
            start_default=FREE_CEILING,
            start_min=MIN_START,
        )

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int = 0,
        start: int | None = None,
        context: GameContext | None = None,
    ) -> DeathrollState:
        del context
        if len(players) != 2:
            raise InvalidMove("Deathroll needs two players.")

        if self.free:
            ceiling = start if start is not None else FREE_CEILING
            if ceiling < MIN_START:
                raise InvalidMove(f"The starting ceiling must be at least {MIN_START}.")
            return DeathrollState(last_roll=ceiling, seed=seed)
        if bet < MIN_START:
            raise InvalidMove(f"Deathroll needs a wager of at least {MIN_START} eddies.")
        return DeathrollState(last_roll=bet, seed=seed)

    def act(
        self,
        state: DeathrollState,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> DeathrollState:
        del context
        if seat not in (0, 1):
            raise NotPlaying
        if _finished(state):
            raise InvalidMove("The game is already over.")
        if seat != state.turn:
            raise NotYourTurn
        if action != "roll":
            raise InvalidMove("Roll the dice.")

        value = _roll(state.seed, state.roll_count, state.last_roll)
        recent = [*state.recent, Roll(seat=seat, value=value)][-RECENT_LIMIT:]
        state = state.model_copy(update={"recent": recent, "roll_count": state.roll_count + 1})
        if value == 1:
            return state
        return state.model_copy(update={"last_roll": value, "turn": 1 - seat})

    def finish(self, state: DeathrollState) -> Finish | None:
        if not _finished(state):
            return None

        loser = state.recent[-1].seat
        return Finish(seats={loser: "loss", 1 - loser: "win"}, reason="complete")

    def public_text(self, state: DeathrollState) -> str:
        if not state.recent:
            return f"**Range 1–{state.last_roll:,}**\nNo rolls yet."

        last = state.recent[-1]
        rolls = "\n".join(f"-# {roll.value:,}" for roll in state.recent)
        return f"**Range 1–{state.last_roll:,}**\nLast roll: **{last.value:,}** (seat {last.seat + 1})\n-# Rolls\n{rolls}"

    def legal_actions(self, state: DeathrollState, seat: int) -> list[str]:
        if _finished(state):
            return []
        return ["roll"] if seat == state.turn else []


def _finished(state: DeathrollState) -> bool:
    return bool(state.recent) and state.recent[-1].value == 1


def _roll(seed: str, index: int, ceiling: int) -> int:
    """Derive one roll from the seed; sha256, not the process-randomised ``hash``."""
    digest = hashlib.sha256(f"{seed}:{index}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % ceiling + 1
