"""Pure Blackjack: a six-deck shoe, an S17 dealer, and the house paytable.

No Discord, no clock, no randomness beyond the seed. One hand is one game row,
so the shoe is rebuilt for every hand and never shared between players.
"""

import random
from typing import Final, Literal

from pydantic import BaseModel, Field

from songbird.games.base import BaseEngine, Finish, GameContext, GameMeta, InvalidMove

_RANKS: Final = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
_SUITS: Final = ("S", "H", "D", "C")
_DECKS: Final = 6
_RESHUFFLE_AT: Final = 30

_SUIT_SYMBOLS: Final = {"S": ":spades:", "H": ":hearts:", "D": ":diamonds:", "C": ":clubs:"}
_HOLE: Final = ":flower_playing_cards:"

_PLAYER: Final = "player"
_DEALER: Final = "dealer"
_DONE: Final = "done"


class BlackjackState(BaseModel):
    shoe: list[str]
    shoe_index: int = Field(default=0, ge=0)
    player: list[str] = Field(default_factory=list)
    dealer: list[str] = Field(default_factory=list)
    bet: int = Field(default=0, ge=0)
    doubled: bool = False
    phase: Literal["player", "dealer", "done"] = "player"
    seed: str = ""


def value(hand: list[str]) -> int:
    """The best total at or under 21; aces count 11 until that would bust."""
    total = 0
    aces = 0
    for card in hand:
        rank = card[:-1]
        if rank == "A":
            aces += 1
            total += 11
        elif rank in {"J", "Q", "K"}:
            total += 10
        else:
            total += int(rank)
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return total


def is_soft(hand: list[str]) -> bool:
    """True while an ace still counts as 11, so the hand cannot bust on one card."""
    total = 0
    aces = 0
    for card in hand:
        rank = card[:-1]
        if rank == "A":
            aces += 1
            total += 11
        elif rank in {"J", "Q", "K"}:
            total += 10
        else:
            total += int(rank)
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return aces > 0 and total <= 21


def _shoe(seed: str) -> list[str]:
    cards = [rank + suit for _ in range(_DECKS) for suit in _SUITS for rank in _RANKS]
    random.Random(seed).shuffle(cards)
    return cards


def _card(code: str) -> str:
    return f"{code[:-1]}{_SUIT_SYMBOLS[code[-1]]}"


def _natural(hand: list[str]) -> bool:
    return len(hand) == 2 and value(hand) == 21


def _draw(state: BlackjackState) -> tuple[BlackjackState, str]:
    shoe = state.shoe
    index = state.shoe_index
    if len(shoe) - index < _RESHUFFLE_AT:
        shoe, index = _shoe(state.seed), 0
    card = shoe[index]
    return state.model_copy(update={"shoe": shoe, "shoe_index": index + 1}), card


def _deal(state: BlackjackState, hand: str) -> BlackjackState:
    state, card = _draw(state)
    cards = [*getattr(state, hand), card]
    return state.model_copy(update={hand: cards})


class BlackjackEngine(BaseEngine):
    meta = GameMeta(
        kind="blackjack",
        name="Blackjack",
        emoji="🃏",
        players=1,
        rated=False,
        wagering=False,
        house=True,
        dm=True,
        min_bet=10,
        ttl_minutes=10,
        phase=1,
    )
    state_model: type[BaseModel] = BlackjackState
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
        if len(players) != 1:
            raise InvalidMove("Blackjack is a single-player game.")
        if bet <= 0:
            raise InvalidMove("Place a bet before the deal.")

        state = BlackjackState(shoe=_shoe(seed), seed=seed, bet=bet)
        for _ in range(2):
            state = _deal(state, _PLAYER)
            state = _deal(state, _DEALER)

        # Both naturals and either natural resolve immediately, including the peek.
        if _natural(state.player) or _natural(state.dealer):
            return state.model_copy(update={"phase": _DONE})
        return state

    def act(
        self,
        state: BaseModel,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> BaseModel:
        del context
        if not isinstance(state, BlackjackState):
            raise InvalidMove("Wrong state for Blackjack.")
        if seat != 0:
            raise InvalidMove("Blackjack is a single-player game.")
        if state.phase != _PLAYER:
            raise InvalidMove("That hand is already finished.")

        if action == "hit":
            state = _deal(state, _PLAYER)
            # 21 cannot improve, so the hand stands without another click.
            if value(state.player) >= 21:
                return self._play_dealer(state)
            return state

        if action == "stand":
            return self._play_dealer(state)

        if action == "double":
            if len(state.player) != 2 or state.doubled:
                raise InvalidMove("Double is only available on the first two cards.")
            state = _deal(state, _PLAYER).model_copy(update={"bet": state.bet * 2, "doubled": True})
            return self._play_dealer(state)

        raise InvalidMove("Choose hit, stand, or double.")

    def finish(self, state: BaseModel) -> Finish | None:
        if not isinstance(state, BlackjackState):
            raise InvalidMove("Wrong state for Blackjack.")
        if state.phase != _DONE:
            return None

        outcome, _ = self._result(state)
        payout = {
            "win": state.bet * 5 // 2 if _natural(state.player) else state.bet * 2,
            "draw": state.bet,
            "loss": 0,
        }[outcome]
        return Finish(seats={0: outcome}, payouts={0: payout}, reason="bust" if value(state.player) > 21 else "complete")

    def extra_stake(self, state: BaseModel, action: str) -> int:
        """The double escrows one more stake before its card is dealt."""
        if isinstance(state, BlackjackState) and action == "double":
            return state.bet
        return 0

    def public_text(self, state: BaseModel) -> str:
        if not isinstance(state, BlackjackState):
            raise InvalidMove("Wrong state for Blackjack.")

        hidden = state.phase == _PLAYER
        dealer_cards = [_card(state.dealer[0])]
        dealer_cards.extend([_HOLE] if hidden else [_card(card) for card in state.dealer[1:]])
        dealer_total = "" if hidden else f" · **{value(state.dealer)}**"

        player_total = f" · **{value(state.player)}**"
        if is_soft(state.player):
            player_total += " (soft)"

        lines = [
            f"**Dealer**{dealer_total}",
            " ".join(dealer_cards),
            "",
            f"**You**{player_total}",
            " ".join(_card(card) for card in state.player),
        ]
        if state.phase == _PLAYER:
            lines.extend(["", "**Your move.**"])
        return "\n".join(lines)

    def result_text(self, state: BaseModel) -> str | None:
        """The finished hand's headline, so the renderer can make it prominent."""
        if not isinstance(state, BlackjackState) or state.phase != _DONE:
            return None
        return self._result(state)[1]

    def legal_actions(self, state: BaseModel, seat: int) -> list[str]:
        if not isinstance(state, BlackjackState) or seat != 0 or state.phase != _PLAYER:
            return []
        actions = ["hit", "stand"]
        if len(state.player) == 2 and not state.doubled:
            actions.append("double")
        return actions

    def _play_dealer(self, state: BlackjackState) -> BlackjackState:
        if value(state.player) > 21:
            return state.model_copy(update={"phase": _DONE})
        while value(state.dealer) < 17:
            state = _deal(state, _DEALER)
        return state.model_copy(update={"phase": _DONE})

    @staticmethod
    def _result(state: BlackjackState) -> tuple[str, str]:
        player = value(state.player)
        dealer = value(state.dealer)
        if player > 21:
            return "loss", "Bust. You lose."
        if dealer > 21:
            return "win", "Dealer busts. You win."
        if _natural(state.player) and _natural(state.dealer):
            return "draw", "Both blackjack. It is a draw."
        if _natural(state.player):
            return "win", "Blackjack! You win."
        if _natural(state.dealer):
            return "loss", "Dealer blackjack. You lose."
        if player > dealer:
            return "win", "You win."
        if player == dealer:
            return "draw", "It is a draw."
        return "loss", "You lose."
