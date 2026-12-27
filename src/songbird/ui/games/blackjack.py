"""The Blackjack bet panel and the one ephemeral hand message."""

from asyncio import sleep
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, cast
from uuid import UUID

import structlog
from discord import ButtonStyle, Client, Color, HTTPException, Interaction, PartialEmoji, SelectOption
from discord.ui import ActionRow, BaseView, Button, DesignerView, Select, TextDisplay

from songbird.db.models.games.game import GameSnapshot, GameStatus
from songbird.db.models.games.wallet import GameWallet
from songbird.games.base import GameError, StaleMove
from songbird.games.blackjack import BlackjackEngine, BlackjackState, is_soft, value
from songbird.ui.custom_components import CallbackButton, generate_container
from songbird.utils import emojis
from songbird.utils.constants import SColor
from songbird.utils.permissions import can_interact

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)

BET_PRESETS = (10, 25, 50, 100, 250)
CARD_DELAY = 1.5

_FACE: dict[str, PartialEmoji] = {
    "A": emojis.CARD_A,
    "2": emojis.CARD_2,
    "3": emojis.CARD_3,
    "4": emojis.CARD_4,
    "5": emojis.CARD_5,
    "6": emojis.CARD_6,
    "7": emojis.CARD_7,
    "8": emojis.CARD_8,
    "9": emojis.CARD_9,
    "10": emojis.CARD_10,
    "J": emojis.CARD_J,
    "Q": emojis.CARD_Q,
    "K": emojis.CARD_K,
}

_STATIC: dict[str, PartialEmoji] = {
    "A": emojis.CARD_A_STATIC,
    "2": emojis.CARD_2_STATIC,
    "3": emojis.CARD_3_STATIC,
    "4": emojis.CARD_4_STATIC,
    "5": emojis.CARD_5_STATIC,
    "6": emojis.CARD_6_STATIC,
    "7": emojis.CARD_7_STATIC,
    "8": emojis.CARD_8_STATIC,
    "9": emojis.CARD_9_STATIC,
    "10": emojis.CARD_10_STATIC,
    "J": emojis.CARD_J_STATIC,
    "Q": emojis.CARD_Q_STATIC,
    "K": emojis.CARD_K_STATIC,
}


class _Reveal(NamedTuple):
    """How much of each hand is face up, and which single card is animating."""

    player: int
    dealer: int
    hole: bool = False
    animated: tuple[Literal["player", "dealer"], int] | None = None


def _settled(state: BlackjackState) -> _Reveal:
    if state.phase == "player":
        return _Reveal(len(state.player), min(1, len(state.dealer)), True)
    return _Reveal(len(state.player), len(state.dealer), False)


def _card_row(cards: list[str], visible: int, *, animated: int | None) -> str:
    return " ".join(
        str(_FACE[card[:-1]] if index == animated else _STATIC[card[:-1]]) for index, card in enumerate(cards[:visible])
    )


def _table_text(state: BlackjackState, reveal: _Reveal) -> str:
    hand, index = reveal.animated or (None, -1)
    dealer_animated = index if hand == "dealer" else None
    player_animated = index if hand == "player" else None

    dealer_cards = state.dealer[: reveal.dealer]
    dealer_row = _card_row(state.dealer, reveal.dealer, animated=dealer_animated)
    if reveal.hole:
        dealer_row = f"{dealer_row} {emojis.CARD_BACK_STATIC}".strip()
    dealer_total = "" if reveal.hole or not dealer_cards else f" · **{value(dealer_cards)}**"

    player_cards = state.player[: reveal.player]
    player_total = "" if not player_cards else f" · **{value(player_cards)}**"
    if is_soft(player_cards):
        player_total += " (soft)"
    player_row = _card_row(state.player, reveal.player, animated=player_animated)

    lines = [f"**Dealer**{dealer_total}"]
    if dealer_row:
        lines.append(f"# {dealer_row}")
    lines.extend(["", f"**You**{player_total}"])
    if player_row:
        lines.append(f"# {player_row}")
    return "\n".join(lines)


def _dealer_draws(state: BlackjackState, start: int) -> list[_Reveal]:
    return [_Reveal(len(state.player), index + 1, False, ("dealer", index)) for index in range(start, len(state.dealer))]


def _steps(old: BlackjackState | None, new: BlackjackState) -> list[_Reveal]:
    """The edits between the hands already shown and the new settled view."""
    if old is None:
        steps = [
            _Reveal(1, 0, False, ("player", 0)),
            _Reveal(1, 1, False, ("dealer", 0)),
            _Reveal(2, 1, False, ("player", 1)),
            _Reveal(2, 1, True),
        ]
        if new.phase == "done":
            steps.append(_Reveal(2, 2, False, ("dealer", 1)))
            steps.extend(_dealer_draws(new, 2))
        return steps

    hole = old.phase == "player"
    dealer_visible = min(1, len(new.dealer)) if hole else len(old.dealer)
    steps = [_Reveal(index + 1, dealer_visible, hole, ("player", index)) for index in range(len(old.player), len(new.player))]
    if new.phase == "done":
        if hole and len(new.dealer) >= 2:
            steps.append(_Reveal(len(new.player), 2, False, ("dealer", 1)))
            dealer_visible = 2
        steps.extend(_dealer_draws(new, dealer_visible))
    return steps


async def _animate(
    interaction: Interaction,
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    old_state: BlackjackState | None,
    balance: int | None,
) -> None:
    """Edit one card into the table at a time, then draw the settled view."""
    state = services.game.state(snapshot.game)
    steps = _steps(old_state, state) if isinstance(state, BlackjackState) else []

    for reveal in steps:
        try:
            await interaction.edit_original_response(
                view=BlackjackView(snapshot, services, balance=balance, reveal=reveal, dealing=True)
            )
        except HTTPException:
            logger.warning("Blackjack reveal could not edit the hand", game_id=str(snapshot.game.game_id))
            return
        await sleep(CARD_DELAY)

    try:
        await interaction.edit_original_response(view=BlackjackView(snapshot, services, balance=balance))
    except HTTPException:
        logger.warning("Blackjack reveal could not draw the final hand", game_id=str(snapshot.game.game_id))


class _BetSelect(Select[Any]):
    def __init__(
        self,
        amounts: list[int],
        selected: int,
        *,
        user_id: int,
        on_pick: Callable[[Interaction, int], Awaitable[None]],
    ) -> None:
        super().__init__(
            placeholder="Bet amount",
            min_values=1,
            max_values=1,
            options=[SelectOption(label=f"{amount:,} eddies", value=str(amount), default=amount == selected) for amount in amounts],
            custom_id="blackjack:bet",
        )
        self._user_id = user_id
        self._on_pick = on_pick

    async def callback(self, interaction: Interaction) -> None:
        values = self.values or []
        if values and await can_interact(interaction, self._user_id):
            await self._on_pick(interaction, int(values[0]))


class BetView(DesignerView):
    """Ephemeral: pick a stake, then Deal opens the hand in this same message."""

    def __init__(
        self,
        services: "ServiceContainer",
        wallet: GameWallet,
        *,
        user_id: int,
        guild_id: int | None,
        selected: int | None = None,
    ) -> None:
        super().__init__(timeout=300)
        self.services = services
        self.wallet = wallet
        self.user_id = user_id
        self.guild_id = guild_id
        amounts = self._amounts(wallet.balance)
        self.amount = selected if selected in amounts else (amounts[0] if amounts else None)
        self._busy = False

        components: list[Any] = [
            TextDisplay(
                f"**{wallet.balance:,} eddies**\n"
                "-# Pick a stake and press Deal. Blackjack pays 3:2 and the dealer stands on all 17s."
            )
        ]
        if amounts:
            components.append(ActionRow(_BetSelect(amounts, self.amount or 0, user_id=user_id, on_pick=self._pick)))
            components.append(
                ActionRow(
                    CallbackButton(
                        "Deal",
                        self._deal,
                        author_id=user_id,
                        style=ButtonStyle.primary,
                        custom_id="blackjack:deal",
                    )
                )
            )
        else:
            components.append(TextDisplay("-# Not enough eddies for the minimum bet. Claim or win some first."))

        self.add_item(
            generate_container(
                title="## 🃏 Blackjack",
                subtitle="-# One hand, settled in eddies.",
                components=components,
                color=SColor.SONGBIRD,
            )
        )

    @staticmethod
    def _amounts(balance: int) -> list[int]:
        return [amount for amount in BET_PRESETS if amount <= balance]

    async def _pick(self, interaction: Interaction, amount: int) -> None:
        await interaction.response.defer()
        await interaction.edit_original_response(
            view=BetView(
                self.services,
                await self.services.wallet.get(self.user_id),
                user_id=self.user_id,
                guild_id=self.guild_id,
                selected=amount,
            )
        )

    async def _deal(self, interaction: Interaction) -> None:
        amount = self.amount
        if amount is None:
            return
        if self._busy:
            # A double click while the first deal is still running: acknowledge and ignore.
            await interaction.response.defer()
            return
        self._busy = True
        await interaction.response.defer()
        try:
            await self._deal_now(interaction, amount)
        finally:
            self._busy = False

    async def _deal_now(self, interaction: Interaction, amount: int) -> None:
        try:
            snapshot = await self.services.game.create_lobby("blackjack", self.user_id, self.guild_id, None, stake=amount)
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            await self._redraw(interaction)
            return
        except Exception:
            logger.exception("Failed to create a blackjack hand", user_id=self.user_id)
            await interaction.followup.send("The deal could not be started.", ephemeral=True)
            return

        try:
            snapshot = await self.services.game.start(snapshot.game.game_id, self.user_id)
            wallet = await self.services.wallet.get(self.user_id)
        except GameError as error:
            await self._abandon(snapshot.game.game_id)
            await interaction.followup.send(str(error), ephemeral=True)
            await self._redraw(interaction)
            return
        except Exception:
            logger.exception("Failed to deal a blackjack hand", user_id=self.user_id, game_id=str(snapshot.game.game_id))
            await self._abandon(snapshot.game.game_id)
            await interaction.followup.send("The deal could not be started.", ephemeral=True)
            return

        await _animate(interaction, snapshot, self.services, old_state=None, balance=wallet.balance)

    async def _redraw(self, interaction: Interaction) -> None:
        """Re-render after a rejection, so a drained balance shows the claim hint."""
        try:
            wallet = await self.services.wallet.get(self.user_id)
        except Exception:
            logger.exception("Failed to refresh a blackjack bet panel", user_id=self.user_id)
            return
        await interaction.edit_original_response(
            view=BetView(
                self.services,
                wallet,
                user_id=self.user_id,
                guild_id=self.guild_id,
                selected=self.amount,
            )
        )

    async def _abandon(self, game_id: UUID) -> None:
        try:
            await self.services.game.leave(game_id, self.user_id)
        except Exception:
            logger.exception("Failed to refund an abandoned blackjack hand", user_id=self.user_id, game_id=str(game_id))


class _ActionButton(Button[Any]):
    def __init__(self, game_id: str, action: str, label: str, style: ButtonStyle, *, disabled: bool) -> None:
        super().__init__(
            label=label,
            style=style,
            custom_id=f"game:{game_id}:{action}",
            disabled=disabled,
        )
        self.action = action

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, BlackjackView):
            await view.act(interaction, self.action)


class BlackjackView(DesignerView):
    """Persistent: the seat's hand, edited in place after every action."""

    def __init__(
        self,
        snapshot: GameSnapshot,
        services: "ServiceContainer",
        *,
        seat: int | None = None,
        balance: int | None = None,
        reveal: _Reveal | None = None,
        dealing: bool = False,
    ) -> None:
        super().__init__(timeout=None)
        self.services = services
        self.seat = seat
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)
        self.user_id = snapshot.players[0].user_id if snapshot.players else None
        self.state = services.game.state(snapshot.game)
        self.dealing = dealing
        self.reveal = reveal or (_settled(self.state) if isinstance(self.state, BlackjackState) else _Reveal(0, 0))
        self._busy = False

        engine = cast(BlackjackEngine, services.game.engine(snapshot.game.kind))
        state = self.state
        active = snapshot.game.status is GameStatus.ACTIVE and isinstance(state, BlackjackState) and not dealing
        if isinstance(state, BlackjackState):
            text = _table_text(state, self.reveal)
            stake = snapshot.players[0].stake if snapshot.players else state.bet
            in_hand = state.phase == "player"
            can_double = in_hand and len(state.player) == 2 and not state.doubled
            if can_double and balance is not None:
                can_double = balance >= state.bet
        else:
            text = "The hand could not be loaded."
            stake = 0
            in_hand = False
            can_double = False

        finish = engine.finish(state) if isinstance(state, BlackjackState) and not dealing else None
        result = None
        color = SColor.SONGBIRD
        if finish is not None and isinstance(state, BlackjackState):
            headline = engine.result_text(state) or "Hand finished."
            outcome = finish.seats.get(0)
            payout = (finish.payouts or {}).get(0, 0)
            if outcome == "win":
                result = f"**👑 {headline} +{max(payout - stake, 0):,} eddies.**"
                color = Color.green()
            elif outcome == "draw":
                result = f"**🤝 {headline} {payout:,} eddies returned.**"
                color = Color.greyple()
            else:
                result = f"**🏳️ {headline} {stake:,} eddies lost.**"
                color = Color.red()

        components: list[Any] = [TextDisplay(result)] if result else []
        components.append(TextDisplay(text))
        components.extend(
            [
                TextDisplay(f"-# Stake: {stake:,} eddies"),
                ActionRow(
                    _ActionButton(str(self.game_id), "hit", "Hit", ButtonStyle.primary, disabled=not active or not in_hand),
                    _ActionButton(str(self.game_id), "stand", "Stand", ButtonStyle.secondary, disabled=not active or not in_hand),
                    _ActionButton(
                        str(self.game_id), "double", "Double", ButtonStyle.success, disabled=not active or not can_double
                    ),
                    _ActionButton(str(self.game_id), "leave", "Leave", ButtonStyle.danger, disabled=not active or not in_hand),
                ),
            ]
        )

        subtitle = "-# Dealing…" if dealing else "-# Your hand." if active else "-# Hand finished."
        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} {self.meta.name}",
                subtitle=subtitle,
                components=components,
                color=color,
                delete_button=False,
            )
        )

    async def act(self, interaction: Interaction, action: str) -> None:
        user = interaction.user
        if user is None:
            return
        if self._busy:
            # A second click while the reveal runs: acknowledge and ignore.
            await interaction.response.defer()
            return
        self._busy = True
        await interaction.response.defer()

        try:
            # Leave is a stand: the hand must still be resolved, never walked away from.
            service_action = "stand" if action == "leave" else action
            try:
                snapshot = await self.services.game.play(self.game_id, user.id, service_action)
            except StaleMove as error:
                await interaction.followup.send(str(error), ephemeral=True)
                current = await self.services.game.get(self.game_id)
                if current is not None:
                    await interaction.edit_original_response(view=BlackjackView(current, self.services))
                return
            except GameError as error:
                await interaction.followup.send(str(error), ephemeral=True)
                return
            except Exception:
                logger.exception(
                    "Failed to apply a Blackjack action",
                    user_id=user.id,
                    username=user.name,
                    game_id=str(self.game_id),
                )
                await interaction.followup.send("That move could not be applied.", ephemeral=True)
                return

            balance = None
            try:
                balance = (await self.services.wallet.get(user.id)).balance
            except Exception:
                logger.exception("Failed to load a Blackjack balance", user_id=user.id, game_id=str(self.game_id))

            await _animate(
                interaction,
                snapshot,
                self.services,
                old_state=self.state if isinstance(self.state, BlackjackState) else None,
                balance=balance,
            )
        finally:
            self._busy = False


def build_view(
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    seat: int | None = None,
    client: Client | None = None,
) -> BaseView:
    del client
    return BlackjackView(snapshot, services, seat=seat)
