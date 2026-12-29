"""The Connect 4 board: seven column buttons plus Resign."""

from typing import TYPE_CHECKING, Any, cast

import structlog
from discord import ButtonStyle, Client, Interaction
from discord.ui import ActionRow, BaseView, Button, DesignerView, TextDisplay

from songbird.db.models.games.game import GameSnapshot, GameStatus
from songbird.games.base import GameError, StaleMove
from songbird.games.connect4 import Connect4Engine, Connect4State
from songbird.ui.custom_components import generate_container
from songbird.ui.games.boards import refresh_boards, result_text, turn_marker
from songbird.utils import emojis
from songbird.utils.constants import SColor

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)

_COLUMNS_PER_ROW = 5


class _DropButton(Button[Any]):
    def __init__(self, game_id: str, column: int, *, disabled: bool) -> None:
        super().__init__(
            label=str(column + 1),
            style=ButtonStyle.primary,
            custom_id=f"game:{game_id}:drop:{column}",
            disabled=disabled,
        )
        self.action = f"drop:{column}"

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, Connect4View):
            await view.act(interaction, self.action)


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
        if isinstance(view, Connect4View):
            await view.act(interaction, "resign")


class Connect4View(DesignerView):
    """Persistent: every click resolves the game from its custom_id and the DB."""

    def __init__(self, snapshot: GameSnapshot, services: "ServiceContainer", *, seat: int | None = None) -> None:
        super().__init__(timeout=None)
        self.services = services
        self.seat = seat
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)

        engine = cast(Connect4Engine, services.game.engine(snapshot.game.kind))
        state = services.game.state(snapshot.game)
        active = snapshot.game.status is GameStatus.ACTIVE
        outcome = result_text(snapshot)

        turn_seat = state.turn if isinstance(state, Connect4State) and active else None
        players = "\n".join(
            f"{turn_marker(turn_seat == player.seat)} {'🔴' if player.seat == 0 else '🟡'} <@{player.user_id}>"
            for player in snapshot.players
        )
        bet = f"\n-# Bet: {snapshot.game.bet:,} eddies" if snapshot.game.bet else ""

        board = engine.public_text(state) if isinstance(state, Connect4State) else "The board could not be loaded."
        turn_user = (
            next((player.user_id for player in snapshot.players if player.seat == state.turn), None)
            if isinstance(state, Connect4State) and active
            else None
        )
        text = f"{board}\n\n**{emojis.TURN_ARROW} <@{turn_user}> to move.**" if turn_user is not None else board

        components: list[Any] = [TextDisplay(text)]
        if outcome:
            components.append(TextDisplay(outcome))
        components.append(TextDisplay(f"{players}{bet}"))

        # A shared board cannot know who is looking, so full columns are the only
        # cosmetic disable; a non-player click is refused by the service.
        legal = set(engine.legal_actions(state, state.turn)) if isinstance(state, Connect4State) else set()
        for start in range(0, 7, _COLUMNS_PER_ROW):
            buttons: list[Button[Any]] = [
                _DropButton(
                    str(self.game_id),
                    column,
                    disabled=not active or f"drop:{column}" not in legal,
                )
                for column in range(start, min(start + _COLUMNS_PER_ROW, 7))
            ]
            if start + _COLUMNS_PER_ROW >= 7:
                buttons.append(_ResignButton(str(self.game_id), disabled=not active))
            components.append(ActionRow(*buttons))

        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} {self.meta.name}",
                subtitle="-# First to four in a row wins." if active else "-# Game over.",
                components=components,
                delete_button=False,
                color=SColor.SONGBIRD,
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
                    lambda board_seat: Connect4View(current, self.services, seat=board_seat),
                )
            return
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to apply a Connect 4 action",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That move could not be applied.", ephemeral=True)
            return

        await refresh_boards(interaction, snapshot, lambda board_seat: Connect4View(snapshot, self.services, seat=board_seat))


def build_view(
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    seat: int | None = None,
    client: Client | None = None,
) -> BaseView:
    del client
    return Connect4View(snapshot, services, seat=seat)
