"""The contract every game engine implements.

Engines are pure: no Discord, no database, no clock, no randomness. Static
configuration is injected when the registry is built; per-call data arrives
through :class:`GameContext`.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class GameError(Exception):
    """Base for user-visible game rejections."""

    default_message = "That game action could not be completed."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.default_message)


class InvalidMove(GameError):
    default_message = "That move is not valid."


class NotYourTurn(GameError):
    default_message = "It is not your turn."


class NotPlaying(GameError):
    default_message = "You are not playing this game."


class UnknownGame(GameError):
    default_message = "Unknown game."


class GameDisabled(GameError):
    default_message = "That game is currently disabled."


class GuildDisabled(GameError):
    default_message = "Games are turned off in this server."


class InvalidBet(GameError):
    default_message = "That bet is not valid."


class WagerCapExceeded(GameError):
    default_message = "That bet is above the wager cap."


class InsufficientFunds(GameError):
    default_message = "You do not have enough eddies."


class LobbyClosed(GameError):
    default_message = "That lobby is no longer open."


class LobbyFull(GameError):
    default_message = "That table is already full."


class AlreadyJoined(GameError):
    default_message = "You are already at that table."


class NotInvited(GameError):
    default_message = "That challenge was not sent to you."


class Kicked(GameError):
    default_message = "You were kicked from that lobby."


class HostOnly(GameError):
    default_message = "Only the host can do that."


class AlreadyPlaying(GameError):
    default_message = "You are already in a live game in this channel."


class StaleMove(GameError):
    default_message = "That move was already made."


class GameStateVersionError(GameError):
    default_message = "This game was saved by a newer version and cannot be loaded."


class DailyError(GameError):
    default_message = "The daily transmission is unavailable."


class DailyFinished(DailyError):
    default_message = "Today's transmission is already finished."


class InvalidGuess(DailyError):
    default_message = "Enter a five-letter word."


class NotAWord(DailyError):
    default_message = "That word is not in the allowed list."


class GameMeta(BaseModel):
    kind: str = Field(min_length=1)
    name: str = Field(min_length=1)
    emoji: str = Field(min_length=1)
    players: int = Field(default=2, ge=1)
    rated: bool = True
    wagering: bool = True
    house: bool = False
    dm: bool = True
    min_bet: int = Field(default=10, ge=0)
    # Some versus games are wager-only; 0 is not a free match but an invalid table.
    requires_bet: bool = False
    # A free versus table still asks for a number (Deathroll's opening ceiling).
    start_default: int = Field(default=0, ge=0)
    ttl_minutes: int | None = Field(default=None, ge=1)
    phase: int = Field(default=1, ge=1)


class GameContext(BaseModel):
    """Data that only exists at call time, never static configuration."""

    guilds: tuple[tuple[int, str, int], ...] = ()
    # Injected at start so a game with a placement window never reads the clock itself.
    now: datetime | None = None


class Finish(BaseModel):
    seats: dict[int, str]
    payouts: dict[int, int]
    reason: str


@runtime_checkable
class Engine(Protocol):
    meta: GameMeta
    state_model: type[BaseModel]
    schema_version: int

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        context: GameContext | None = None,
    ) -> BaseModel: ...

    def act(
        self,
        state: BaseModel,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> BaseModel: ...

    def finish(self, state: BaseModel) -> Finish | None: ...

    def extra_stake(self, state: BaseModel, action: str) -> int: ...

    def migrate(self, raw: dict[str, Any], from_version: int) -> dict[str, Any]: ...

    def public_text(self, state: BaseModel) -> str: ...

    def private_text(self, state: BaseModel, seat: int) -> str | None: ...

    def legal_actions(self, state: BaseModel, seat: int) -> list[str]: ...


class BaseEngine:
    """Defaults every engine inherits; override only what the game needs."""

    meta: GameMeta
    state_model: type[BaseModel]
    schema_version: int = 1

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        context: GameContext | None = None,
    ) -> BaseModel:
        raise NotImplementedError

    def act(
        self,
        state: BaseModel,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> BaseModel:
        raise NotImplementedError

    def finish(self, state: BaseModel) -> Finish | None:
        raise NotImplementedError

    def extra_stake(self, state: BaseModel, action: str) -> int:
        """Escrow the amount an action adds to the player's stake before it lands."""
        del state, action
        return 0

    def migrate(self, raw: dict[str, Any], from_version: int) -> dict[str, Any]:
        del from_version
        return raw

    def public_text(self, state: BaseModel) -> str:
        raise NotImplementedError

    def private_text(self, state: BaseModel, seat: int) -> str | None:
        del state, seat
        return None

    def legal_actions(self, state: BaseModel, seat: int) -> list[str]:
        del state, seat
        return []


def versus_payouts(seats: dict[int, str], stakes: dict[int, int]) -> dict[int, int]:
    """Gross returns for a winner-takes-all finish.

    A win pays the whole pot, a draw refunds a seat's own stake, and a loss
    keeps nothing. Two winners would double the money, so that is a bug, not a
    rule: raise instead of paying it.
    """
    winners = [seat for seat, outcome in seats.items() if outcome == "win"]
    if len(winners) > 1:
        raise ValueError("versus_payouts supports exactly one winner")

    if winners:
        pot = sum(stakes.get(seat, 0) for seat in seats)
        return {winners[0]: pot}

    return {seat: stakes.get(seat, 0) for seat, outcome in seats.items() if outcome == "draw"}


def forfeit_finish(
    seats: Sequence[int],
    stakes: dict[int, int],
    resigning_seat: int,
) -> Finish:
    """The one quit path shared by resign and idle claims."""
    if resigning_seat not in seats:
        raise ValueError("the resigning seat is not occupied")

    outcomes = {seat: ("forfeit" if seat == resigning_seat else "win") for seat in seats}
    # A solo quit has no opponent to award the pot to; refund instead.
    payouts = {resigning_seat: stakes.get(resigning_seat, 0)} if len(seats) == 1 else versus_payouts(outcomes, stakes)
    return Finish(seats=outcomes, payouts=payouts, reason="forfeit")
