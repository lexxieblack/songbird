"""The Deathroll board: one Roll button, one Resign, and the shrinking range."""

from typing import TYPE_CHECKING, Any, cast

import structlog
from discord import ButtonStyle, Client, Interaction
from discord.ui import ActionRow, BaseView, Button, DesignerView, TextDisplay

from songbird.db.models.games.game import GameSnapshot, GameStatus
from songbird.games.base import GameError, StaleMove
from songbird.games.deathroll import DeathrollEngine, DeathrollState
from songbird.ui.custom_components import generate_container
from songbird.ui.games.boards import refresh_boards, result_text, turn_marker
from songbird.utils import emojis

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)


class _RollButton(Button[Any]):
    def __init__(self, game_id: str, *, disabled: bool) -> None:
        super().__init__(
            label="Roll",
            emoji="🎲",
            style=ButtonStyle.primary,
            custom_id=f"game:{game_id}:roll",
            disabled=disabled,
        )

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, DeathrollView):
            await view.act(interaction, "roll")


class _ResignButton(Button[Any]):
    def __init__(self, game_id: str, *, disabled: bool) -> None:
        super().__init__(
            label="Resign",
            style=ButtonStyle.danger,
            custom_id=f"game:{game_id}:resign",
            disabled=disabled,
        )

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, DeathrollView):
            await view.act(interaction, "resign")


class DeathrollView(DesignerView):
    """Persistent: every click resolves the game from its custom_id and the DB."""

    def __init__(self, snapshot: GameSnapshot, services: "ServiceContainer", *, seat: int | None = None) -> None:
        super().__init__(timeout=None)
        self.services = services
        self.seat = seat
        self.snapshot = snapshot
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)

        engine = cast(DeathrollEngine, services.game.engine(snapshot.game.kind))
        state = services.game.state(snapshot.game)
        active = snapshot.game.status is GameStatus.ACTIVE
        outcome = result_text(snapshot)

        components: list[Any] = [TextDisplay(_board_text(engine, state, snapshot, outcome=outcome))]
        components.append(
            ActionRow(
                _RollButton(str(self.game_id), disabled=not active),
                _ResignButton(str(self.game_id), disabled=not active),
            )
        )

        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} {self.meta.name}",
                subtitle="-# First to roll a 1 loses." if active else "-# Game over.",
                components=components,
                delete_button=False,
            )
        )

    async def act(self, interaction: Interaction, action: str) -> None:
        user = interaction.user
        if user is None:
            return
        await interaction.response.defer()

        try:
            if action == "resign":
                snapshot = await self.services.game.resign(self.game_id, user.id)
            else:
                snapshot = await self.services.game.play(self.game_id, user.id, action)
        except StaleMove as error:
            await interaction.followup.send(str(error), ephemeral=True)
            current = await self.services.game.get(self.game_id)
            if current is not None:
                await refresh_boards(
                    interaction,
                    current,
                    lambda board_seat: DeathrollView(current, self.services, seat=board_seat),
                )
            return
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to apply a Deathroll action",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That roll could not be applied.", ephemeral=True)
            return

        await refresh_boards(
            interaction,
            snapshot,
            lambda board_seat: DeathrollView(snapshot, self.services, seat=board_seat),
        )


def _board_text(
    engine: DeathrollEngine,
    state: object,
    snapshot: GameSnapshot,
    *,
    outcome: str | None,
) -> str:
    if not isinstance(state, DeathrollState):
        return "The board could not be loaded."

    names = {player.seat: f"<@{player.user_id}>" for player in snapshot.players}
    stake = f"Wager: {snapshot.game.bet:,} eddies" if engine.meta.stakes_money else "Free table"
    active = snapshot.game.status is GameStatus.ACTIVE
    players = (
        "\n".join(f"-# {turn_marker(active and state.turn == player.seat)} {names[player.seat]}" for player in snapshot.players)
        + f"\n-# {stake}"
    )

    headline = outcome or f"**{emojis.TURN_ARROW} {names[state.turn]}'s turn.**"

    return "\n".join([headline, "", engine.public_text(state), "", players])


def build_view(
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    seat: int | None = None,
    client: Client | None = None,
) -> BaseView:
    del client
    return DeathrollView(snapshot, services, seat=seat)
