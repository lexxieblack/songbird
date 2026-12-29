"""The Battleship board, its private fire panel, and the fleet placement surface."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import structlog
from discord import ButtonStyle, Client, ComponentType, Interaction, SelectOption
from discord.ui import ActionRow, BaseView, Button, DesignerView, Select, TextDisplay

from songbird.db.models.games.game import GameSnapshot, GameStatus
from songbird.games.base import GameError, StaleMove
from songbird.games.battleship import COLUMNS, ROWS, SIZE, BattleshipEngine, BattleshipState
from songbird.ui.custom_components import generate_container
from songbird.ui.games.boards import refresh_boards, result_text, turn_marker
from songbird.utils.constants import SColor

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)


def _due(state: BattleshipState) -> bool:
    """The placement window has closed and someone still owes a fleet."""
    return state.place_until is not None and datetime.now(UTC) >= state.place_until and not all(side.placed for side in state.sides)


class _ColumnSelect(Select[Any]):
    def __init__(self, game_id: str, *, prefix: str, disabled: bool, selected: int | None = None) -> None:
        super().__init__(
            select_type=ComponentType.string_select,
            placeholder="Column",
            custom_id=f"game:{game_id}:{prefix}-column",
            disabled=disabled,
            options=[
                SelectOption(label=chr(65 + column), value=str(column), emoji=COLUMNS[column], default=column == selected)
                for column in range(SIZE)
            ],
        )

    async def callback(self, interaction: Interaction) -> None:
        await _select(self, interaction, column=True)


class _RowSelect(Select[Any]):
    def __init__(self, game_id: str, *, prefix: str, disabled: bool, selected: int | None = None) -> None:
        super().__init__(
            select_type=ComponentType.string_select,
            placeholder="Row",
            custom_id=f"game:{game_id}:{prefix}-row",
            disabled=disabled,
            options=[
                SelectOption(label=str(row + 1), value=str(row), emoji=ROWS[row], default=row == selected) for row in range(SIZE)
            ],
        )

    async def callback(self, interaction: Interaction) -> None:
        await _select(self, interaction, column=False)


async def _select(select: Select[Any], interaction: Interaction, *, column: bool) -> None:
    values = select.values or []
    view = select.view
    if not values or not isinstance(view, BattleshipView | FirePanelView):
        await interaction.response.defer()
        return

    if column:
        view.column = int(values[0])
    else:
        view.row = int(values[0])
    await interaction.response.edit_message(view=view.rebuild())


class _ActionButton(Button[Any]):
    def __init__(self, game_id: str, key: str, label: str, action: str, *, style: ButtonStyle, disabled: bool) -> None:
        super().__init__(label=label, style=style, custom_id=f"game:{game_id}:{key}", disabled=disabled)
        self.action = action

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, BattleshipView | FirePanelView | PlacementView):
            await view.act(interaction, self.action)


class BattleshipView(DesignerView):
    """The board: the target grid in a guild, the player's own board in a DM."""

    def __init__(
        self,
        snapshot: GameSnapshot,
        services: "ServiceContainer",
        *,
        seat: int | None = None,
        column: int | None = None,
        row: int | None = None,
    ) -> None:
        super().__init__(timeout=None)
        self.services = services
        self.snapshot = snapshot
        self.seat = seat
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)
        self.state = cast(BattleshipState, services.game.state(snapshot.game))
        self.column = column
        self.row = row

        engine = cast(BattleshipEngine, services.game.engine(snapshot.game.kind))
        active = snapshot.game.status is GameStatus.ACTIVE
        placed = all(side.placed for side in self.state.sides)
        chosen = column is not None and row is not None

        turn_seat = self.state.turn if active and placed else None
        players = "\n".join(
            f"{turn_marker(turn_seat == player.seat)} {'🔴' if player.seat == 0 else '🟡'} <@{player.user_id}>"
            for player in snapshot.players
        )
        bet = f"\n-# Bet: {snapshot.game.bet:,} eddies" if snapshot.game.bet else ""

        outcome = result_text(snapshot)
        if seat is None:
            text = engine.public_text(self.state)
        else:
            text = engine.target_text(self.state, seat) or engine.public_text(self.state)
        if outcome is None and active:
            turn_user = next((player.user_id for player in snapshot.players if player.seat == self.state.turn), None)
            names = {self.state.turn: f"<@{turn_user}>"} if turn_user is not None else None
            text = f"{text}\n\n**{engine.status_text(self.state, names=names)}**"

        components: list[Any] = [TextDisplay(text)]
        if outcome:
            components.append(TextDisplay(outcome))
        components.append(TextDisplay(f"{players}{bet}"))

        if seat is None:
            components.append(
                ActionRow(
                    _ActionButton(
                        str(self.game_id),
                        "fire",
                        "Fire",
                        "fire",
                        style=ButtonStyle.primary,
                        disabled=not active or not placed,
                    ),
                    _ActionButton(
                        str(self.game_id),
                        "fleet",
                        "Place fleet" if not placed else "My fleet",
                        "fleet",
                        style=ButtonStyle.secondary,
                        disabled=not active,
                    ),
                    _ActionButton(
                        str(self.game_id),
                        "resign",
                        "Resign",
                        "resign",
                        style=ButtonStyle.danger,
                        disabled=not active,
                    ),
                )
            )
        else:
            components.append(
                ActionRow(_ColumnSelect(str(self.game_id), prefix="board", disabled=not active or not placed, selected=column))
            )
            components.append(
                ActionRow(_RowSelect(str(self.game_id), prefix="board", disabled=not active or not placed, selected=row))
            )
            components.append(
                ActionRow(
                    _ActionButton(
                        str(self.game_id),
                        "fire",
                        "Fire",
                        "fire",
                        style=ButtonStyle.primary,
                        disabled=not active or not placed or not chosen,
                    ),
                    _ActionButton(
                        str(self.game_id),
                        "fleet",
                        "My fleet",
                        "fleet",
                        style=ButtonStyle.secondary,
                        disabled=not active,
                    ),
                    _ActionButton(
                        str(self.game_id),
                        "resign",
                        "Resign",
                        "resign",
                        style=ButtonStyle.danger,
                        disabled=not active,
                    ),
                )
            )

        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} {self.meta.name}",
                subtitle=self._subtitle(seat, placed, not active),
                components=components,
                delete_button=False,
                color=SColor.SONGBIRD,
            )
        )

    @staticmethod
    def _subtitle(seat: int | None, placed: bool, finished: bool) -> str:
        if finished:
            return "-# Game over."
        if not placed:
            return "-# Press Place fleet to set up your grid."
        if seat is None:
            return "-# Press Fire to open your private controls."
        return "-# Pick a column and a row, then Fire."

    def rebuild(self) -> "BattleshipView":
        return BattleshipView(
            self.snapshot,
            self.services,
            seat=self.seat,
            column=self.column,
            row=self.row,
        )

    def _seat_for(self, user_id: int) -> int | None:
        if self.seat is not None:
            return self.seat
        return next((player.seat for player in self.snapshot.players if player.user_id == user_id), None)

    def _selected_cell(self) -> int | None:
        if self.column is None or self.row is None:
            return None
        return self.row * SIZE + self.column

    async def act(self, interaction: Interaction, action: str) -> None:
        user = interaction.user
        if user is None:
            return

        if action == "fleet":
            await self._show_fleet(interaction)
            return
        if action == "fire" and self.seat is None:
            await self._open_panel(interaction)
            return

        cell = self._selected_cell()
        if action == "fire" and cell is None:
            await interaction.response.send_message("Pick a column and a row first.", ephemeral=True)
            return

        await interaction.response.defer()
        try:
            await self._auto_if_due(user.id)
            if action == "resign":
                snapshot = await self.services.game.resign(self.game_id, user.id)
            elif action == "fire" and cell is not None:
                snapshot = await self.services.game.play(self.game_id, user.id, f"fire:{cell}")
            else:
                return
        except StaleMove as error:
            await interaction.followup.send(str(error), ephemeral=True)
            current = await self.services.game.get(self.game_id)
            if current is not None:
                await refresh_boards(
                    interaction,
                    current,
                    lambda board_seat: build_view(current, self.services, seat=board_seat),
                )
            self.column = None
            self.row = None
            return
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to apply a Battleship action",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That action could not be applied.", ephemeral=True)
            return

        self.column = None
        self.row = None
        await refresh_boards(
            interaction,
            snapshot,
            lambda board_seat: build_view(snapshot, self.services, seat=board_seat),
        )

    async def _auto_if_due(self, user_id: int) -> GameSnapshot | None:
        if not _due(self.state):
            return None
        return await self.services.game.play(self.game_id, user_id, "auto")

    async def _open_panel(self, interaction: Interaction) -> None:
        user = interaction.user
        if user is None:
            return
        seat = self._seat_for(user.id)
        if seat is None:
            await interaction.response.send_message("You are not playing this game.", ephemeral=True)
            return

        current = await self.services.game.get(self.game_id)
        if current is None:
            await interaction.response.send_message("That game is no longer available.", ephemeral=True)
            return
        await interaction.response.send_message(
            view=FirePanelView(current, self.services, seat=seat),
            ephemeral=True,
        )

    async def _show_fleet(self, interaction: Interaction) -> None:
        user = interaction.user
        if user is None:
            return
        seat = self._seat_for(user.id)
        if seat is None:
            await interaction.response.send_message("You are not playing this game.", ephemeral=True)
            return

        current = await self.services.game.get(self.game_id)
        if current is None:
            await interaction.response.send_message("That game is no longer available.", ephemeral=True)
            return
        await interaction.response.send_message(view=PlacementView(current, self.services, seat=seat), ephemeral=True)


class FirePanelView(DesignerView):
    """The private guild controls: reused in place, so firing never spawns messages."""

    def __init__(
        self,
        snapshot: GameSnapshot,
        services: "ServiceContainer",
        *,
        seat: int,
        column: int | None = None,
        row: int | None = None,
        notice: str | None = None,
    ) -> None:
        super().__init__(timeout=None)
        self.services = services
        self.snapshot = snapshot
        self.seat = seat
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)
        self.state = cast(BattleshipState, services.game.state(snapshot.game))
        self.column = column
        self.row = row
        self.notice = notice

        engine = cast(BattleshipEngine, services.game.engine(snapshot.game.kind))
        active = snapshot.game.status is GameStatus.ACTIVE
        placed = all(side.placed for side in self.state.sides)
        chosen = column is not None and row is not None

        components: list[Any] = [
            TextDisplay(engine.private_text(self.state, seat) or ""),
            TextDisplay(notice or f"**{engine.status_text(self.state)}**"),
            ActionRow(_ColumnSelect(str(self.game_id), prefix="panel", disabled=not active or not placed, selected=column)),
            ActionRow(_RowSelect(str(self.game_id), prefix="panel", disabled=not active or not placed, selected=row)),
            ActionRow(
                _ActionButton(
                    str(self.game_id),
                    "panel-fire",
                    "Fire",
                    "fire",
                    style=ButtonStyle.primary,
                    disabled=not active or not placed or not chosen,
                ),
                _ActionButton(
                    str(self.game_id),
                    "panel-close",
                    "Close",
                    "close",
                    style=ButtonStyle.secondary,
                    disabled=not active,
                ),
            ),
        ]

        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} Your board",
                subtitle="-# Private controls. Only you can see this.",
                components=components,
                delete_button=False,
                color=SColor.SONGBIRD,
            )
        )

    def rebuild(self, notice: str | None = None) -> "FirePanelView":
        return FirePanelView(
            self.snapshot,
            self.services,
            seat=self.seat,
            column=self.column,
            row=self.row,
            notice=notice,
        )

    async def act(self, interaction: Interaction, action: str) -> None:
        user = interaction.user
        if user is None:
            return
        if action == "close":
            await interaction.response.defer()
            await interaction.delete_original_response()
            return
        if self.column is None or self.row is None:
            await interaction.response.edit_message(view=self.rebuild("Pick a column and a row first."))
            return

        cell = self.row * SIZE + self.column
        await interaction.response.defer()
        try:
            await self._auto_if_due(user.id)
            snapshot = await self.services.game.play(self.game_id, user.id, f"fire:{cell}")
        except StaleMove as error:
            current = await self.services.game.get(self.game_id) or self.snapshot
            await refresh_boards(
                interaction,
                current,
                lambda board_seat: build_view(current, self.services, seat=board_seat),
            )
            await interaction.edit_original_response(view=self.rebuild(str(error)))
            return
        except GameError as error:
            await interaction.edit_original_response(view=self.rebuild(str(error)))
            return
        except Exception:
            logger.exception(
                "Failed to fire from the Battleship panel",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.edit_original_response(view=self.rebuild("That shot could not be applied."))
            return

        await refresh_boards(
            interaction,
            snapshot,
            lambda board_seat: build_view(snapshot, self.services, seat=board_seat),
        )
        await interaction.edit_original_response(view=FirePanelView(snapshot, self.services, seat=self.seat))

    async def _auto_if_due(self, user_id: int) -> GameSnapshot | None:
        if not _due(self.state):
            return None
        return await self.services.game.play(self.game_id, user_id, "auto")


class PlacementView(DesignerView):
    """The private fleet surface: re-roll or confirm, then just read your fleet."""

    def __init__(self, snapshot: GameSnapshot, services: "ServiceContainer", *, seat: int) -> None:
        super().__init__(timeout=None)
        self.services = services
        self.snapshot = snapshot
        self.seat = seat
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)
        self.state = cast(BattleshipState, services.game.state(snapshot.game))

        engine = services.game.engine(snapshot.game.kind)
        unplaced = not self.state.sides[seat].placed
        active = snapshot.game.status is GameStatus.ACTIVE

        components: list[Any] = [TextDisplay(engine.private_text(self.state, seat) or "")]
        if unplaced:
            components.append(
                TextDisplay(
                    "-# Shuffle for a new layout, then confirm. An unconfirmed fleet is placed automatically after five minutes."
                )
            )
            components.append(
                ActionRow(
                    _ActionButton(
                        str(self.game_id),
                        "shuffle",
                        "Shuffle",
                        "shuffle",
                        style=ButtonStyle.secondary,
                        disabled=not active,
                    ),
                    _ActionButton(
                        str(self.game_id),
                        "confirm",
                        "Confirm",
                        "confirm",
                        style=ButtonStyle.success,
                        disabled=not active,
                    ),
                )
            )

        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} Your fleet",
                subtitle="-# Nobody else sees this grid.",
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
            snapshot = await self._auto_if_due(user.id)
            if snapshot is None:
                snapshot = await self.services.game.play(self.game_id, user.id, action)
        except StaleMove as error:
            await interaction.followup.send(str(error), ephemeral=True)
            current = await self.services.game.get(self.game_id)
            if current is not None:
                await refresh_boards(
                    interaction,
                    current,
                    lambda board_seat: build_view(current, self.services, seat=board_seat),
                )
            return
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to place a Battleship fleet",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That action could not be applied.", ephemeral=True)
            return

        await refresh_boards(
            interaction,
            snapshot,
            lambda board_seat: build_view(snapshot, self.services, seat=board_seat),
        )
        if interaction.message is not None and all(board.message_id != interaction.message.id for board in snapshot.boards):
            await interaction.edit_original_response(view=PlacementView(snapshot, self.services, seat=self.seat))

    async def _auto_if_due(self, user_id: int) -> GameSnapshot | None:
        if not _due(self.state):
            return None
        return await self.services.game.play(self.game_id, user_id, "auto")


def build_view(
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    seat: int | None = None,
    client: Client | None = None,
) -> BaseView:
    """A DM seat board during placement is the placement surface; the public board never is."""
    del client
    state = services.game.state(snapshot.game)
    if (
        snapshot.game.status is GameStatus.ACTIVE
        and seat is not None
        and isinstance(state, BattleshipState)
        and not state.sides[seat].placed
    ):
        return PlacementView(snapshot, services, seat=seat)
    return BattleshipView(snapshot, services, seat=seat)
