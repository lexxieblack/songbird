"""The Tic-Tac-Toe board: nine cell buttons, plus Resign or Play again.

One message serves both kinds. The versus board carries Resign; the solo board
swaps it for Play again once the game is over.
"""

from typing import TYPE_CHECKING, Any, cast

import structlog
from discord import ButtonStyle, Client, Interaction
from discord.ui import ActionRow, BaseView, Button, DesignerView, TextDisplay

from songbird.db.models.games.game import GameSnapshot, GameStatus
from songbird.games.base import GameError, StaleMove
from songbird.games.tictactoe import CELLS, EMPTY, MARKS, TicTacToeEngine, TicTacToeState
from songbird.ui.custom_components import generate_container
from songbird.ui.games.boards import refresh_boards, result_text, turn_marker
from songbird.ui.games.solo import start_solo
from songbird.utils import emojis

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)

SOLO_KIND = "tictactoe_solo"
_MARKS: tuple[str, str] = (MARKS[1], MARKS[2])


class _CellButton(Button[Any]):
    def __init__(self, game_id: str, cell: int, mark: str, *, disabled: bool) -> None:
        super().__init__(
            label=mark,
            style=ButtonStyle.primary if mark == MARKS[EMPTY] else ButtonStyle.secondary,
            custom_id=f"game:{game_id}:place:{cell}",
            disabled=disabled,
        )
        self.action = f"place:{cell}"

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, TicTacToeView):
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
        if isinstance(view, TicTacToeView):
            await view.act(interaction, "resign")


class _AgainButton(Button[Any]):
    def __init__(self, game_id: str) -> None:
        super().__init__(
            label="Play again",
            style=ButtonStyle.success,
            custom_id=f"game:{game_id}:again",
        )

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, TicTacToeView):
            await view.play_again(interaction)


class TicTacToeView(DesignerView):
    """Persistent: every click resolves the game from its custom_id and the DB."""

    def __init__(self, snapshot: GameSnapshot, services: "ServiceContainer", *, seat: int | None = None) -> None:
        super().__init__(timeout=None)
        self.services = services
        self.seat = seat
        self.snapshot = snapshot
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)

        engine = cast(TicTacToeEngine, services.game.engine(snapshot.game.kind))
        state = services.game.state(snapshot.game)
        active = snapshot.game.status is GameStatus.ACTIVE
        solo = self.meta.players == 1

        if isinstance(state, TicTacToeState):
            text = engine.public_text(state)
            board = state.board
            legal = set(engine.legal_actions(state, state.turn)) if active else set()
            finished = engine.finish(state) is not None
            outcome = result_text(snapshot)
        else:
            text = "The board could not be loaded."
            board = [EMPTY] * CELLS
            legal = set()
            finished = False
            outcome = None

        turn_seat = state.turn if isinstance(state, TicTacToeState) and active else None
        player_lines = [
            f"{turn_marker(turn_seat == player.seat)} {_MARKS[player.seat]} <@{player.user_id}>" for player in snapshot.players
        ]
        if solo:
            player_lines.append(f"{turn_marker(turn_seat == 1)} 🤖")
        players = "\n".join(player_lines)
        bet = f"\n-# Bet: {snapshot.game.bet:,} eddies" if snapshot.game.bet else ""

        turn_user = (
            next((player.user_id for player in snapshot.players if player.seat == state.turn), None)
            if isinstance(state, TicTacToeState) and active and not solo
            else None
        )
        if turn_user is not None:
            text = f"**{emojis.TURN_ARROW} <@{turn_user}> to move.**"
        elif solo and active:
            text = f"**{emojis.TURN_ARROW} {text}**"

        # The buttons are the board, so the text is just the state of play.
        components: list[Any] = [TextDisplay(outcome or text), TextDisplay(f"{players}{bet}")]

        for start in range(0, CELLS, 3):
            components.append(
                ActionRow(
                    *[
                        _CellButton(
                            str(self.game_id),
                            cell,
                            MARKS[board[cell]],
                            disabled=not active or board[cell] != EMPTY or f"place:{cell}" not in legal or finished,
                        )
                        for cell in range(start, start + 3)
                    ]
                )
            )

        if solo:
            if snapshot.game.status is GameStatus.FINISHED:
                components.append(ActionRow(_AgainButton(str(self.game_id))))
        else:
            components.append(ActionRow(_ResignButton(str(self.game_id), disabled=not active)))

        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} {self.meta.name}",
                subtitle="-# Three in a row wins." if active else "-# Game over.",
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
                    lambda board_seat: TicTacToeView(current, self.services, seat=board_seat),
                )
            return
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to apply a Tic-Tac-Toe action",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That move could not be applied.", ephemeral=True)
            return

        await refresh_boards(
            interaction,
            snapshot,
            lambda board_seat: TicTacToeView(snapshot, self.services, seat=board_seat),
        )

    async def play_again(self, interaction: Interaction) -> None:
        user = interaction.user
        if user is None:
            return
        if not any(player.user_id == user.id for player in self.snapshot.players):
            await interaction.response.send_message("That game is not yours.", ephemeral=True)
            return
        await interaction.response.defer()

        channel_id = self.snapshot.game.channel_id
        message = interaction.message
        if channel_id is None or message is None:
            await interaction.followup.send("That board could not be reset.", ephemeral=True)
            return

        try:
            snapshot = await start_solo(
                self.services,
                kind=SOLO_KIND,
                user_id=user.id,
                guild_id=self.snapshot.game.guild_id,
                channel_id=channel_id,
                message_id=message.id,
            )
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to start another Tic-Tac-Toe game",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That game could not be restarted.", ephemeral=True)
            return

        await interaction.edit_original_response(view=TicTacToeView(snapshot, self.services))


def build_view(
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    seat: int | None = None,
    client: Client | None = None,
) -> BaseView:
    del client
    return TicTacToeView(snapshot, services, seat=seat)
