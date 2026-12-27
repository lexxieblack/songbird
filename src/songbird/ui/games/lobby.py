"""The shared lobby surface for every game with capacity > 1."""

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from discord import AllowedMentions, ButtonStyle, Client, Interaction
from discord.ui import ActionRow, BaseView, Button, DesignerModal, DesignerView, InputText, Label, Section, TextDisplay

from songbird.db.models.games.game import GameSnapshot, GameStatus
from songbird.games.base import GameError, GameMeta
from songbird.ui.custom_components import CallbackButton, generate_container
from songbird.ui.games.boards import refresh_boards
from songbird.ui.games.help import HelpView, entries

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer


class WagerModal(DesignerModal):
    """Ask for a wager, or for the starting number of a free versus table."""

    def __init__(
        self,
        *,
        label: str,
        placeholder: str,
        default: int,
        minimum: int,
        on_submit: Callable[[Interaction, int], Awaitable[None]],
    ) -> None:
        self.number = InputText(placeholder=placeholder, value=str(default), max_length=9)
        self._minimum = minimum
        self._on_submit = on_submit
        super().__init__(Label(label, self.number), title=label)

    async def callback(self, interaction: Interaction) -> None:
        raw = (self.number.value or "").strip().replace(",", "")
        if not raw.isdigit():
            await interaction.response.send_message("Enter a whole number.", ephemeral=True)
            return
        amount = int(raw)
        if amount < self._minimum:
            await interaction.response.send_message(f"Enter at least {self._minimum:,}.", ephemeral=True)
            return
        await interaction.response.defer()
        await self._on_submit(interaction, amount)


class _LobbyButton(Button[Any]):
    def __init__(self, game_id: str, action: str, label: str, style: ButtonStyle) -> None:
        super().__init__(label=label, style=style, custom_id=f"game:{game_id}:{action}")
        self.game_id = game_id
        self.action = action

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if not isinstance(view, LobbyView):
            return
        await view.act(interaction, self.action)


class _HowButton(Button[Any]):
    """Open the rules for this game; anyone who can see the lobby may press it."""

    def __init__(self, items: list[tuple[str, str]], kind: str, game_id: str) -> None:
        super().__init__(label="How", style=ButtonStyle.secondary, custom_id=f"game:{game_id}:help")
        self._items = items
        self._kind = kind

    async def callback(self, interaction: Interaction) -> None:
        await interaction.response.send_message(
            view=HelpView(self._items, self._kind),
            ephemeral=True,
            allowed_mentions=AllowedMentions.none(),
        )


def _stake(meta: GameMeta, bet: int) -> str:
    if not bet:
        return "No wager"
    if meta.stakes_money:
        return f"Bet: {bet:,} eddies"
    return f"Starting number: {bet:,}"


class LobbyView(DesignerView):
    """Persistent: each button resolves the game from its custom_id."""

    def __init__(
        self,
        snapshot: GameSnapshot,
        services: "ServiceContainer",
        *,
        seat: int | None = None,
    ) -> None:
        super().__init__(timeout=None)
        self.services = services
        self.seat = seat
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)
        self._help_items = entries(services.game.enabled_metas())
        # The one seat the host may kick. Capacity 2 today, so a single button is enough.
        self._kickable_id = next(
            (player.user_id for player in snapshot.players if player.user_id != snapshot.game.host_id),
            None,
        )

        joined = {player.seat: player for player in snapshot.players}
        lines: list[str] = []
        for slot in range(snapshot.game.capacity):
            player = joined.get(slot)
            if player is None:
                lines.append(f"`{slot + 1}.` *empty*")
            else:
                suffix = " · host" if slot == 0 else ""
                lines.append(f"`{slot + 1}.` <@{player.user_id}>{suffix}")

        components: list[Any] = [
            TextDisplay(
                f"**{self.meta.emoji} {self.meta.name}**\n"
                f"-# Waiting for {len(snapshot.players)}/{snapshot.game.capacity} · "
                f"{_stake(self.meta, snapshot.game.bet)}"
            ),
        ]
        seats: TextDisplay[Any, Any] = TextDisplay("\n".join(lines))
        if self._kickable_id is not None and snapshot.game.host_id is not None:
            components.append(
                Section(
                    seats,
                    accessory=CallbackButton(
                        "Kick",
                        lambda interaction: self.act(interaction, "kick"),
                        author_id=snapshot.game.host_id,
                        custom_id=f"game:{self.game_id}:kick",
                    ),
                )
            )
        else:
            components.append(seats)
        if snapshot.game.invitee_id is not None:
            components.append(TextDisplay(f"-# Reserved for <@{snapshot.game.invitee_id}>."))

        components.append(
            ActionRow(
                _LobbyButton(str(self.game_id), "join", "Join", ButtonStyle.success),
                _LobbyButton(str(self.game_id), "leave", "Leave", ButtonStyle.secondary),
                _LobbyButton(str(self.game_id), "start", "Start", ButtonStyle.primary),
                _LobbyButton(str(self.game_id), "cancel", "Cancel", ButtonStyle.danger),
                _HowButton(self._help_items, self.meta.kind, str(self.game_id)),
            )
        )

        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} {self.meta.name}",
                subtitle="-# The host starts once every seat is filled.",
                components=components,
                delete_button=False,
            )
        )

    async def act(self, interaction: Interaction, action: str) -> None:
        user = interaction.user
        if user is None:
            return
        target = self._kickable_id
        if action == "kick" and target is None:
            return
        await interaction.response.defer()
        try:
            if action == "join":
                snapshot = await self.services.game.join(self.game_id, user.id)
            elif action == "leave":
                snapshot = await self.services.game.leave(self.game_id, user.id)
            elif action == "kick" and target is not None:
                snapshot = await self.services.game.kick(self.game_id, user.id, target)
            elif action == "start":
                snapshot = await self.services.game.start(self.game_id, user.id)
            else:
                snapshot = await self.services.game.leave(self.game_id, user.id)
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return

        if action == "start" and snapshot.game.kind in {"portau", "portau_solo"}:
            from songbird.ui.games.portau import animate_portau_start

            snapshot = await animate_portau_start(
                interaction,
                snapshot,
                self.services,
                client=interaction.client,
                opening=True,
            )
        await refresh_boards(
            interaction,
            snapshot,
            lambda seat: self.view_for(snapshot, seat, actor_id=user.id, client=interaction.client),
        )

    def view_for(
        self,
        snapshot: GameSnapshot,
        seat: int | None,
        *,
        actor_id: int | None = None,
        client: Client | None = None,
    ) -> BaseView:
        """One board per message: a DM match renders the game separately for each seat."""
        if snapshot.game.status is GameStatus.LOBBY:
            return LobbyView(snapshot, self.services, seat=seat)
        if snapshot.game.status is not GameStatus.ACTIVE:
            # A public board is dismissable by whoever acted; a DM copy by its seat.
            owner = actor_id if seat is None else snapshot.seats.get(seat, actor_id)
            return _closed_view(owner)

        from songbird.ui.games import render

        return render(snapshot, self.services, seat=seat, client=client)


def _closed_view(delete_author_id: int | None = None) -> DesignerView:
    view = DesignerView(timeout=None)
    view.add_item(
        generate_container(
            title="## Lobby closed",
            subtitle="-# This table is no longer open.",
            components=[],
            delete_author_id=delete_author_id,
        )
    )
    return view
