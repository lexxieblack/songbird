"""Pure Portau: a 13-slot open-hand card game with Jokers and trades.

Two engines share one ruleset. ``PortauEngine`` is the two-player table;
``SoloPortauEngine`` plays the same game against a seeded lookahead bot.
Suits carry no rules, so cards are stored as rank plus a suit key and Jokers
are the only special code.
"""

import random
from typing import Final, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from songbird.games.base import BaseEngine, Finish, GameContext, GameMeta, InvalidMove, NotYourTurn
from songbird.utils import emojis

RANKS: Final = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
SLOTS: Final = len(RANKS)
HAND_SIZE: Final = 4
MAX_TRADES: Final = 4
SUITS: Final = ("S", "M", "B", "C")
JOKER: Final = "JOKER"


def is_joker(card: str) -> bool:
    return card == JOKER


def card_rank(card: str) -> str:
    if is_joker(card):
        raise ValueError("a Joker has no rank")
    return card[:-1]


def slot_for(card: str) -> int:
    return RANKS.index(card_rank(card))


def empty_slots(board: list[str | None]) -> list[int]:
    return [slot for slot, card in enumerate(board) if card is None]


def board_full(board: list[str | None]) -> bool:
    return all(card is not None for card in board)


def points_for(board: list[str | None], slot: int) -> int:
    """The points a card placed in ``slot`` would score right now."""
    left = next((index for index in range(slot - 1, -1, -1) if board[index] is not None), None)
    right = next((index for index in range(slot + 1, SLOTS) if board[index] is not None), None)
    if left is None or right is None:
        return 2
    if slot - left == right - slot:
        return 7
    return 4


class PortauPlayer(BaseModel):
    hand: list[str] = Field(default_factory=list)
    fresh: list[bool] = Field(default_factory=list)
    score: int = Field(default=0, ge=0)
    trades_left: int = Field(default=MAX_TRADES, ge=0, le=MAX_TRADES)

    @model_validator(mode="after")
    def _fresh_matches_hand(self) -> "PortauPlayer":
        if len(self.fresh) != len(self.hand):
            raise ValueError("fresh flags must match the hand")
        return self


class PortauState(BaseModel):
    deck: list[str]
    deck_index: int = Field(default=0, ge=0)
    board: list[str | None] = Field(min_length=SLOTS, max_length=SLOTS)
    players: list[PortauPlayer] = Field(min_length=2, max_length=2)
    turn: Literal[0, 1] = 0
    seed: str = ""

    @field_validator("board")
    @classmethod
    def _valid_board(cls, board: list[str | None]) -> list[str | None]:
        for slot, card in enumerate(board):
            if card is None:
                continue
            if is_joker(card):
                continue
            if slot_for(card) != slot:
                raise ValueError("a card must match its board slot")
        return board


def _deck(seed: str) -> list[str]:
    cards = [rank + suit for suit in SUITS for rank in RANKS]
    cards.extend([JOKER] * 4)
    random.Random(seed).shuffle(cards)
    return cards


def _replace(players: list[PortauPlayer], seat: int, player: PortauPlayer) -> list[PortauPlayer]:
    updated = list(players)
    updated[seat] = player
    return updated


class PortauEngine(BaseEngine[PortauState]):
    meta = GameMeta(
        kind="portau",
        name="Portau",
        emoji=str(emojis.PORTAU_LOGO),
        players=2,
        rated=False,
        wagering=True,
        dm=True,
        min_bet=10,
        requires_bet=False,
    )
    state_model = PortauState
    schema_version = 1

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        start: int | None = None,
        context: GameContext | None = None,
    ) -> PortauState:
        del bet, start, context
        if len(players) != 2:
            raise InvalidMove("Portau is a two-player game.")
        return self._build_state(seed)

    def _build_state(self, seed: str) -> PortauState:
        rng = random.Random(seed)
        deck = _deck(seed)
        while True:
            opening = deck.pop(0)
            if not is_joker(opening):
                break
            deck.append(opening)

        board: list[str | None] = [None] * SLOTS
        board[slot_for(opening)] = opening
        hands = [[deck.pop(0) for _ in range(HAND_SIZE)] for _ in range(2)]
        first: Literal[0, 1] = 0 if rng.randrange(2) == 0 else 1
        return PortauState(
            deck=deck,
            board=board,
            players=[PortauPlayer(hand=hands[seat], fresh=[False] * HAND_SIZE) for seat in range(2)],
            turn=first,
            seed=seed,
        )

    def act(
        self,
        state: PortauState,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> PortauState:
        del context
        if board_full(state.board):
            raise InvalidMove("The game is already over.")
        if seat != state.turn:
            raise NotYourTurn

        if action == "discard":
            return self._discard(state, seat)
        if action.startswith("trade:"):
            return self._trade(state, seat, self._index(action, "trade:"))
        if action.startswith("play:"):
            parts = action.split(":")
            if len(parts) == 2:
                return self._play(state, seat, self._index(action, "play:"))
            if len(parts) == 3:
                try:
                    index = int(parts[1])
                    slot = int(parts[2])
                except ValueError:
                    raise InvalidMove("Choose a card and a slot.") from None
                return self._play_joker(state, seat, index, slot)
            raise InvalidMove("Choose a card to play.")
        raise InvalidMove("Choose a card to play or trade.")

    def finish(self, state: PortauState) -> Finish | None:
        if not board_full(state.board):
            return None
        first = state.players[0].score
        second = state.players[1].score
        if first == second:
            return Finish(seats={0: "draw", 1: "draw"}, reason="complete")
        if first > second:
            return Finish(seats={0: "win", 1: "loss"}, reason="complete")
        return Finish(seats={0: "loss", 1: "win"}, reason="complete")

    def public_text(self, state: PortauState) -> str:
        tokens = []
        for card in state.board:
            if card is None:
                tokens.append("·")
            elif is_joker(card):
                tokens.append("🃏")
            else:
                tokens.append(card_rank(card))
        scores = f"**{state.players[0].score} — {state.players[1].score}**"
        return f"**Board**\n{' '.join(tokens)}\n**Scores** {scores}"

    def legal_actions(self, state: PortauState, seat: int) -> list[str]:
        if seat != state.turn or board_full(state.board):
            return []
        player = state.players[seat]
        actions: list[str] = []
        for index, card in enumerate(player.hand):
            if is_joker(card):
                actions.extend(f"play:{index}:{slot}" for slot in empty_slots(state.board))
                continue
            slot = slot_for(card)
            occupant = state.board[slot]
            if occupant is None or occupant == JOKER:
                actions.append(f"play:{index}")
        if self._can_trade(state, player):
            actions.extend(f"trade:{index}" for index, fresh in enumerate(player.fresh) if not fresh)
        if not self._placements(state, seat):
            actions.append("discard")
        return actions

    @staticmethod
    def _index(action: str, prefix: str) -> int:
        raw = action.removeprefix(prefix)
        try:
            index = int(raw)
        except ValueError:
            raise InvalidMove("Choose a card.") from None
        if index < 0:
            raise InvalidMove("Choose a card.")
        return index

    @staticmethod
    def _can_trade(state: PortauState, player: PortauPlayer) -> bool:
        return player.score >= 1 and player.trades_left > 0 and state.deck_index < len(state.deck)

    def _placements(self, state: PortauState, seat: int) -> list[tuple[str, int, int]]:
        """Every legal play action with its immediate points and target slot."""
        player = state.players[seat]
        plays: list[tuple[str, int, int]] = []
        for index, card in enumerate(player.hand):
            if is_joker(card):
                for slot in empty_slots(state.board):
                    plays.append((f"play:{index}:{slot}", points_for(state.board, slot), slot))
                continue
            slot = slot_for(card)
            occupant = state.board[slot]
            if occupant is None:
                plays.append((f"play:{index}", points_for(state.board, slot), slot))
            elif occupant == JOKER:
                plays.append((f"play:{index}", 0, slot))
        return plays

    def _trade(self, state: PortauState, seat: int, index: int) -> PortauState:
        player = state.players[seat]
        if not 0 <= index < len(player.hand):
            raise InvalidMove("Choose a card from your hand.")
        if player.fresh[index]:
            raise InvalidMove("A card drawn by a trade cannot be traded again this turn.")
        if player.score < 1:
            raise InvalidMove("You need at least 1 point to trade.")
        if player.trades_left <= 0:
            raise InvalidMove("You have no trades left this match.")
        if state.deck_index >= len(state.deck):
            raise InvalidMove("The deck is empty.")

        hand = list(player.hand)
        fresh = list(player.fresh)
        del hand[index]
        del fresh[index]
        hand.append(state.deck[state.deck_index])
        fresh.append(True)
        updated = player.model_copy(
            update={
                "hand": hand,
                "fresh": fresh,
                "score": player.score - 1,
                "trades_left": player.trades_left - 1,
            }
        )
        return state.model_copy(
            update={
                "players": _replace(state.players, seat, updated),
                "deck_index": state.deck_index + 1,
            }
        )

    def _play(self, state: PortauState, seat: int, index: int) -> PortauState:
        player = state.players[seat]
        if not 0 <= index < len(player.hand):
            raise InvalidMove("Choose a card from your hand.")
        card = player.hand[index]
        if is_joker(card):
            raise InvalidMove("Choose a slot for the Joker.")
        slot = slot_for(card)
        occupant = state.board[slot]
        if occupant is not None and occupant != JOKER:
            raise InvalidMove("That slot is already filled.")

        hand = list(player.hand)
        fresh = list(player.fresh)
        del hand[index]
        del fresh[index]

        board = list(state.board)
        if occupant == JOKER:
            board[slot] = card
            hand.append(JOKER)
            fresh.append(False)
            updated = player.model_copy(update={"hand": hand, "fresh": fresh})
            state = state.model_copy(update={"board": board, "players": _replace(state.players, seat, updated)})
            return self._pass_turn(state, seat, draw=False)

        gain = points_for(state.board, slot)
        board[slot] = card
        updated = player.model_copy(update={"hand": hand, "fresh": fresh, "score": player.score + gain})
        state = state.model_copy(update={"board": board, "players": _replace(state.players, seat, updated)})
        return self._pass_turn(state, seat, draw=True)

    def _play_joker(self, state: PortauState, seat: int, index: int, slot: int) -> PortauState:
        player = state.players[seat]
        if not 0 <= index < len(player.hand):
            raise InvalidMove("Choose a card from your hand.")
        if not is_joker(player.hand[index]):
            raise InvalidMove("Only a Joker can choose any slot.")
        if not 0 <= slot < SLOTS:
            raise InvalidMove("Choose a slot from the board.")
        if state.board[slot] is not None:
            raise InvalidMove("That slot is already filled.")

        hand = list(player.hand)
        fresh = list(player.fresh)
        del hand[index]
        del fresh[index]
        gain = points_for(state.board, slot)
        board = list(state.board)
        board[slot] = JOKER
        updated = player.model_copy(update={"hand": hand, "fresh": fresh, "score": player.score + gain})
        state = state.model_copy(update={"board": board, "players": _replace(state.players, seat, updated)})
        return self._pass_turn(state, seat, draw=True)

    def _discard(self, state: PortauState, seat: int) -> PortauState:
        if self._placements(state, seat):
            raise InvalidMove("You can only discard when you have no playable card.")
        remaining = len(state.deck) - state.deck_index
        if remaining < HAND_SIZE:
            raise InvalidMove("The deck does not have enough cards to discard.")
        player = state.players[seat]
        hand = [state.deck[state.deck_index + offset] for offset in range(HAND_SIZE)]
        updated = player.model_copy(update={"hand": hand, "fresh": [False] * HAND_SIZE})
        state = state.model_copy(
            update={
                "players": _replace(state.players, seat, updated),
                "deck_index": state.deck_index + HAND_SIZE,
            }
        )
        return self._pass_turn(state, seat, draw=False)

    def _pass_turn(self, state: PortauState, seat: int, *, draw: bool) -> PortauState:
        if board_full(state.board):
            return state
        if draw and state.deck_index < len(state.deck):
            player = state.players[seat]
            hand = list(player.hand)
            fresh = list(player.fresh)
            hand.append(state.deck[state.deck_index])
            fresh.append(False)
            updated = player.model_copy(update={"hand": hand, "fresh": fresh})
            state = state.model_copy(
                update={
                    "players": _replace(state.players, seat, updated),
                    "deck_index": state.deck_index + 1,
                }
            )
        players = [player.model_copy(update={"fresh": [False] * len(player.hand)}) for player in state.players]
        return state.model_copy(update={"players": players, "turn": 1 - seat})


class SoloPortauEngine(PortauEngine):
    """One human against a seeded lookahead bot, free to play."""

    meta = GameMeta(
        kind="portau_solo",
        name="Portau Solo",
        emoji=str(emojis.PORTAU_LOGO),
        players=1,
        rated=False,
        wagering=False,
        dm=True,
        ttl_minutes=30,
    )
    schema_version = 1

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        start: int | None = None,
        context: GameContext | None = None,
    ) -> PortauState:
        del context
        if len(players) != 1:
            raise InvalidMove("Portau Solo is a single-player game.")
        if bet or start:
            raise InvalidMove("Portau Solo is free to play.")
        return self._build_state(seed)

    def act(
        self,
        state: PortauState,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> PortauState:
        if seat != 0:
            raise NotYourTurn
        if action == "auto":
            if state.turn != 1:
                raise InvalidMove("The bot is not due to move.")
            if board_full(state.board):
                raise InvalidMove("The game is already over.")
            return self._bot_turn(state)
        state = super().act(state, seat, action, context=context)
        if self.finish(state) is not None or state.turn != 1:
            return state
        return self._bot_turn(state)

    def finish(self, state: PortauState) -> Finish | None:
        finish = super().finish(state)
        if finish is None:
            return None
        return Finish(seats={0: finish.seats[0]}, reason=finish.reason)

    def public_text(self, state: PortauState) -> str:
        if board_full(state.board):
            return super().public_text(state)
        if state.turn == 1:
            return f"{super().public_text(state)}\n**Bot's move.**"
        return f"{super().public_text(state)}\n**Your move.**"

    def bot_turn_steps(self, state: PortauState) -> list[PortauState]:
        """The bot's turn as one state per internal action, trades included."""
        seat = state.turn
        if seat != 1 or board_full(state.board):
            return []
        steps: list[PortauState] = []
        for _ in range(MAX_TRADES + 1):
            player = state.players[seat]
            plays = self._placements(state, seat)
            dead = [index for index, card in enumerate(player.hand) if self._is_dead(state, card)]
            eligible_dead = [index for index in dead if not player.fresh[index]]
            can_trade = self._can_trade(state, player) and any(not fresh for fresh in player.fresh)
            if not can_trade:
                break
            if not plays:
                index = eligible_dead[0] if eligible_dead else next(index for index, fresh in enumerate(player.fresh) if not fresh)
                state = self._trade(state, seat, index)
                steps.append(state)
                continue
            if eligible_dead and player.score >= 2:
                state = self._trade(state, seat, eligible_dead[0])
                steps.append(state)
                continue
            break

        plays = self._placements(state, seat)
        if not plays:
            steps.append(self._discard(state, seat))
            return steps
        action = self._pick_play(state, seat, plays)
        steps.append(PortauEngine.act(self, state, seat, action))
        return steps

    def _bot_turn(self, state: PortauState) -> PortauState:
        steps = self.bot_turn_steps(state)
        return steps[-1] if steps else state

    @staticmethod
    def _is_dead(state: PortauState, card: str) -> bool:
        if is_joker(card):
            return False
        occupant = state.board[slot_for(card)]
        return occupant is not None and occupant != JOKER

    def _pick_play(self, state: PortauState, seat: int, plays: list[tuple[str, int, int]]) -> str:
        opponent = 1 - seat
        scored: list[tuple[int, int, str]] = []
        for action, gain, slot in plays:
            parts = action.split(":")
            index = int(parts[1])
            card = state.players[seat].hand[index]
            board = list(state.board)
            board[slot] = JOKER if is_joker(card) else card
            reply = self._opponent_best(state, opponent, board)
            scored.append((gain - reply, gain, action))
        best = max(value for value, _, _ in scored)
        tied = [(gain, action) for value, gain, action in scored if value == best]
        top_gain = max(gain for gain, _ in tied)
        choices = sorted(action for gain, action in tied if gain == top_gain)
        rng = random.Random(f"{state.seed}:{self._fingerprint(state)}:{seat}")
        return rng.choice(choices)

    @staticmethod
    def _opponent_best(state: PortauState, seat: int, board: list[str | None]) -> int:
        best = 0
        for card in state.players[seat].hand:
            if is_joker(card):
                for slot in empty_slots(board):
                    best = max(best, points_for(board, slot))
                continue
            slot = slot_for(card)
            if board[slot] is None:
                best = max(best, points_for(board, slot))
        return best

    @staticmethod
    def _fingerprint(state: PortauState) -> str:
        return "|".join(f"{slot}:{card or '-'}" for slot, card in enumerate(state.board)) + f":{state.turn}:{state.deck_index}"
