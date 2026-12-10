"""The Blackjack bet panel and the one ephemeral hand message."""

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import structlog
from discord import ButtonStyle, Color, Interaction, SelectOption
from discord.ui import ActionRow, BaseView, Button, DesignerView, Select, TextDisplay

from songbird.db.models.games.game import GameSnapshot, GameStatus
from songbird.db.models.games.wallet import GameWallet
from songbird.games.base import GameError, StaleMove
from songbird.games.blackjack import BlackjackEngine, BlackjackState
from songbird.ui.custom_components import CallbackButton, generate_container
from songbird.utils.constants import SColor
from songbird.utils.permissions import can_interact

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)

BET_PRESETS = (10, 25, 50, 100, 250)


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
            snapshot = await self.services.game.create_lobby("blackjack", self.user_id, self.guild_id, None, amount)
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

        await interaction.edit_original_response(view=BlackjackView(snapshot, self.services, balance=wallet.balance))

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
    ) -> None:
        super().__init__(timeout=None)
        self.services = services
        self.seat = seat
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)
        self.user_id = snapshot.players[0].user_id if snapshot.players else None
        self.state = services.game.state(snapshot.game)

        engine = cast(BlackjackEngine, services.games[snapshot.game.kind])
        state = self.state
        active = snapshot.game.status is GameStatus.ACTIVE and isinstance(state, BlackjackState)
        if isinstance(state, BlackjackState):
            text = engine.public_text(state)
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

        finish = engine.finish(state) if isinstance(state, BlackjackState) else None
        result = None
        color = SColor.SONGBIRD
        if finish is not None and isinstance(state, BlackjackState):
            headline = engine.result_text(state) or "Hand finished."
            outcome = finish.seats.get(0)
            payout = finish.payouts.get(0, 0)
            if outcome == "win":
                result = f"**✅ {headline} +{max(payout - stake, 0):,} eddies.**"
                color = Color.green()
            elif outcome == "draw":
                result = f"**🤝 {headline} {payout:,} eddies returned.**"
                color = Color.greyple()
            else:
                result = f"**❌ {headline} {stake:,} eddies lost.**"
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

        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} {self.meta.name}",
                subtitle="-# Your hand." if active else "-# Hand finished.",
                components=components,
                color=color,
                delete_button=False,
            )
        )

    async def act(self, interaction: Interaction, action: str) -> None:
        user = interaction.user
        if user is None:
            return
        await interaction.response.defer()

        # Leave is a stand: the hand must still be resolved, never walked away from.
        service_action = "stand" if action == "leave" else action
        try:
            snapshot = await self.services.game.play(self.game_id, user.id, service_action)
        except StaleMove as error:
            await interaction.followup.send(str(error), ephemeral=True)
            current = await self.services.game.get(self.game_id)
            if current is not None:
                await self._show(interaction, current)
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

        await self._show(interaction, snapshot)

    async def _show(self, interaction: Interaction, snapshot: GameSnapshot) -> None:
        if self.user_id is None:
            await interaction.edit_original_response(view=BlackjackView(snapshot, self.services))
            return
        wallet = await self.services.wallet.get(self.user_id)
        await interaction.edit_original_response(view=BlackjackView(snapshot, self.services, balance=wallet.balance))


def build_view(snapshot: GameSnapshot, services: "ServiceContainer", *, seat: int | None = None) -> BaseView:
    return BlackjackView(snapshot, services, seat=seat)
