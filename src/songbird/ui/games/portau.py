"""Portau board and ephemeral hand panel.

The shared board shows both open hands, profiles, scores, and the 13 glowing
slots. Actions live in an ephemeral hand panel opened from the persistent
"Open hand" button so the public board stays readable.
"""

from asyncio import sleep
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import discord
import structlog
from discord import ButtonStyle, Interaction, PartialEmoji
from discord.ui import ActionRow, BaseView, Button, DesignerView, Section, TextDisplay, Thumbnail

from songbird.db.models.games.game import GameSnapshot, GameStatus
from songbird.games.base import GameError, StaleMove
from songbird.games.portau import (
    JOKER,
    RANKS,
    SLOTS,
    PortauEngine,
    PortauPlayer,
    PortauState,
    SoloPortauEngine,
    board_full,
    card_rank,
    is_joker,
    points_for,
)
from songbird.ui.custom_components import generate_container
from songbird.ui.games.boards import refresh_boards, result_text, turn_marker
from songbird.ui.games.solo import start_solo
from songbird.utils import emojis
from songbird.utils.constants import SColor

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)

SOLO_KIND = "portau_solo"
_PANEL_TIMEOUT = 15 * 60
CARD_DELAY = 1.5

_RANK_EMOJI: dict[str, PartialEmoji] = {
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

_RANK_EMOJI_ANIMATED: dict[str, PartialEmoji] = {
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

_RANK_LABEL: dict[str, str] = {
    "A": "🇦",
    "2": "2️⃣",
    "3": "3️⃣",
    "4": "4️⃣",
    "5": "5️⃣",
    "6": "6️⃣",
    "7": "7️⃣",
    "8": "8️⃣",
    "9": "9️⃣",
    "10": "🔟",
    "J": "🇯",
    "Q": "🇶",
    "K": "🇰",
}


def _card_emoji(card: str, *, animated: bool = False) -> str | PartialEmoji:
    if is_joker(card):
        return emojis.CARD_JOKER if animated else emojis.CARD_JOKER_STATIC
    return _RANK_EMOJI_ANIMATED[card_rank(card)] if animated else _RANK_EMOJI[card_rank(card)]


def _slot_emoji(board: list[str | None], slot: int, *, animated: bool = False) -> str | PartialEmoji:
    card = board[slot]
    if card is not None:
        return _card_emoji(card, animated=animated)
    points = points_for(board, slot)
    if points == 7:
        return emojis.PORTAU_SLOT_7
    if points == 4:
        return emojis.PORTAU_SLOT_4
    return emojis.PORTAU_SLOT_EMPTY


def _emoji_row(tokens: list[str]) -> str:
    return "# " + " ".join(tokens)


def _card_row(
    cards: list[str],
    seat: int,
    animated: frozenset[tuple[int, int]] = frozenset(),
) -> str:
    if not cards:
        return "-# No cards."
    return _emoji_row([str(_card_emoji(card, animated=(seat, index) in animated)) for index, card in enumerate(cards)])


def _board_text(state: PortauState, animated_board: frozenset[int] = frozenset()) -> str:
    labels = [_RANK_LABEL[rank] for rank in RANKS]
    slots = [str(_slot_emoji(state.board, slot, animated=slot in animated_board)) for slot in range(SLOTS)]
    lines = [
        "**Board**",
        _emoji_row(labels),
        _emoji_row(slots),
        "-# 4-point slots glow dimly · 7-point slots glow bright.",
    ]
    return "\n".join(lines)


def _hand_text(
    player: PortauPlayer,
    label: str,
    *,
    turn: bool,
    seat: int,
    animated: frozenset[tuple[int, int]] = frozenset(),
) -> str:
    marker = f"{turn_marker(turn)} "
    cards = _card_row(player.hand, seat, animated)
    trades = "trade" if player.trades_left == 1 else "trades"
    return f"{marker}**{label}** · **{player.score} pts** · {player.trades_left} {trades} left\n{cards}"


class _RevealStage(NamedTuple):
    state: PortauState
    turn_seat: int
    animated_board: frozenset[int] = frozenset()
    animated_hands: frozenset[tuple[int, int]] = frozenset()


def _replace_player(state: PortauState, seat: int, player: PortauPlayer) -> PortauState:
    players = [player if index == seat else candidate for index, candidate in enumerate(state.players)]
    return state.model_copy(update={"players": players})


def _without_last_card(state: PortauState, seat: int) -> PortauState:
    player = state.players[seat]
    if not player.hand:
        return state
    updated = player.model_copy(update={"hand": player.hand[:-1], "fresh": player.fresh[:-1]})
    return _replace_player(state, seat, updated).model_copy(update={"deck_index": max(0, state.deck_index - 1)})


def _initial_stage(state: PortauState) -> _RevealStage:
    board = frozenset(slot for slot, card in enumerate(state.board) if card is not None)
    hands = frozenset((seat, index) for seat in (0, 1) for index in range(len(state.players[seat].hand)))
    return _RevealStage(state, state.turn, animated_board=board, animated_hands=hands)


def _human_stages(
    old_state: PortauState,
    mid_state: PortauState,
    action: str,
    seat: int,
) -> list[_RevealStage]:
    player = mid_state.players[seat]
    if action.startswith("trade:"):
        return [_RevealStage(mid_state, seat, animated_hands=frozenset({(seat, len(player.hand) - 1)}))]
    if action == "discard":
        return [
            _RevealStage(
                mid_state,
                seat,
                animated_hands=frozenset((seat, index) for index in range(len(player.hand))),
            )
        ]
    if not action.startswith("play:"):
        return []
    changed = [slot for slot in range(SLOTS) if old_state.board[slot] != mid_state.board[slot]]
    if not changed:
        return []
    slot = changed[0]
    old_card = old_state.board[slot]
    if old_card == JOKER and mid_state.board[slot] != JOKER:
        return [
            _RevealStage(
                mid_state,
                seat,
                animated_board=frozenset({slot}),
                animated_hands=frozenset({(seat, len(player.hand) - 1)}),
            )
        ]
    if board_full(mid_state.board):
        return [_RevealStage(mid_state, seat, animated_board=frozenset({slot}))]
    if mid_state.deck_index <= old_state.deck_index:
        return [_RevealStage(mid_state, seat, animated_board=frozenset({slot}))]
    board_state = _without_last_card(mid_state, seat)
    drawn_index = len(player.hand) - 1
    return [
        _RevealStage(board_state, seat, animated_board=frozenset({slot})),
        _RevealStage(mid_state, seat, animated_hands=frozenset({(seat, drawn_index)})),
    ]


def _bot_stages(before: PortauState, steps: list[PortauState]) -> list[_RevealStage]:
    stages: list[_RevealStage] = []
    prev = before
    for step in steps:
        changed = [slot for slot in range(SLOTS) if prev.board[slot] != step.board[slot]]
        player = step.players[1]
        if not changed:
            if any(player.fresh):
                stages.append(_RevealStage(step, 1, animated_hands=frozenset({(1, len(player.hand) - 1)})))
            else:
                stages.append(
                    _RevealStage(
                        step,
                        1,
                        animated_hands=frozenset((1, index) for index in range(len(player.hand))),
                    )
                )
            prev = step
            continue
        slot = changed[0]
        old_card = prev.board[slot]
        if old_card == JOKER and step.board[slot] != JOKER:
            stages.append(
                _RevealStage(
                    step,
                    1,
                    animated_board=frozenset({slot}),
                    animated_hands=frozenset({(1, len(player.hand) - 1)}),
                )
            )
            prev = step
            continue
        if board_full(step.board):
            stages.append(_RevealStage(step, 1, animated_board=frozenset({slot})))
            prev = step
            continue
        if step.deck_index <= prev.deck_index:
            stages.append(_RevealStage(step, 1, animated_board=frozenset({slot})))
            prev = step
            continue
        board_state = _without_last_card(step, 1)
        drawn_index = len(player.hand) - 1
        stages.append(_RevealStage(board_state, 1, animated_board=frozenset({slot})))
        stages.append(_RevealStage(step, 1, animated_hands=frozenset({(1, drawn_index)})))
        prev = step
    return stages


def _seat_label(
    snapshot: GameSnapshot,
    seat: int,
    client: discord.Client | None,
) -> tuple[str, str | None]:
    if snapshot.game.kind == SOLO_KIND and seat == 1:
        bot = client.user if client is not None else None
        return "🤖 Bot", bot.display_avatar.url if bot is not None else None
    player = next((candidate for candidate in snapshot.players if candidate.seat == seat), None)
    if player is None:
        return f"Seat {seat + 1}", None
    user = client.get_user(player.user_id) if client is not None else None
    avatar = user.display_avatar.url if user is not None else None
    return f"<@{player.user_id}>", avatar


class _OpenHandButton(Button[Any]):
    def __init__(self, game_id: str, *, disabled: bool = False) -> None:
        super().__init__(
            label="Open hand",
            style=ButtonStyle.primary,
            custom_id=f"game:{game_id}:open_hand",
            disabled=disabled,
        )

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, PortauView):
            await view.open_hand(interaction)


class _ResignButton(Button[Any]):
    def __init__(self, game_id: str, *, disabled: bool = False) -> None:
        super().__init__(
            label="Resign",
            style=ButtonStyle.danger,
            custom_id=f"game:{game_id}:resign",
            disabled=disabled,
        )

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, PortauView):
            await view.act(interaction, "resign")


class _AgainButton(Button[Any]):
    def __init__(self, game_id: str, *, disabled: bool = False) -> None:
        super().__init__(
            label="Play again",
            style=ButtonStyle.success,
            custom_id=f"game:{game_id}:again",
            disabled=disabled,
        )

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, PortauView):
            await view.play_again(interaction)


class _PanelButton(Button[Any]):
    def __init__(
        self,
        *,
        game_id: str,
        key: str,
        action: str,
        emoji: str | PartialEmoji | None = None,
        label: str | None = None,
        style: ButtonStyle = ButtonStyle.secondary,
        disabled: bool = False,
    ) -> None:
        super().__init__(
            label=label,
            emoji=emoji,
            style=style,
            custom_id=f"game:{game_id}:hand:{key}",
            disabled=disabled,
        )
        self.action = action

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, (PortauView, PortauHandView)):
            await view.act(interaction, self.action)


def _display_legal_actions(state: PortauState, engine: PortauEngine, seat: int) -> set[str]:
    if board_full(state.board):
        return set()
    if state.turn == seat:
        return set(engine.legal_actions(state, seat))
    probe = state.model_copy(update={"turn": seat})
    return set(engine.legal_actions(probe, seat))


def _joker_actions(legal: set[str], joker_index: int | None) -> list[str]:
    if joker_index is None:
        return []
    prefix = f"play:{joker_index}:"
    return [action for action in legal if action.startswith(prefix)]


def _action_components(
    *,
    state: PortauState,
    seat: int,
    game_id: str,
    legal: set[str],
    joker_index: int | None,
    disabled: bool = False,
) -> list[Any]:
    player = state.players[seat]
    components: list[Any] = []
    joker_actions = _joker_actions(legal, joker_index)
    if joker_index is not None and joker_actions:
        components.append(TextDisplay("**Choose a slot for the Joker**"))
        actions = sorted(joker_actions, key=lambda action: int(action.split(":")[2]))
        buttons: list[Button[Any]] = []
        for action in actions:
            slot = int(action.split(":")[2])
            style = ButtonStyle.primary if points_for(state.board, slot) == 7 and not disabled else ButtonStyle.secondary
            buttons.append(
                _PanelButton(
                    game_id=game_id,
                    key=f"play:{joker_index}:{slot}",
                    action=action,
                    emoji=_slot_emoji(state.board, slot),
                    label=RANKS[slot],
                    style=style,
                    disabled=disabled,
                )
            )
        for start in range(0, len(buttons), 5):
            components.append(ActionRow(*buttons[start : start + 5]))
        components.append(
            ActionRow(
                _PanelButton(
                    game_id=game_id,
                    key="cancel",
                    action="cancel_choose",
                    label="Back",
                    disabled=disabled,
                )
            )
        )
        return components

    components.append(TextDisplay("**Play a card**"))
    play_buttons: list[Button[Any]] = []
    for index, card in enumerate(player.hand):
        if is_joker(card):
            enabled = any(action.startswith(f"play:{index}:") for action in legal) and not disabled
            action = f"choose:{index}"
        else:
            enabled = f"play:{index}" in legal and not disabled
            action = f"play:{index}"
        play_buttons.append(
            _PanelButton(
                game_id=game_id,
                key=f"play:{index}",
                action=action,
                emoji=_card_emoji(card),
                style=ButtonStyle.primary if enabled else ButtonStyle.secondary,
                disabled=not enabled,
            )
        )
    components.append(ActionRow(*play_buttons))

    trades = "trade" if player.trades_left == 1 else "trades"
    components.append(TextDisplay(f"**Trade a card** — costs 1 point · {player.trades_left} {trades} left"))
    trade_buttons: list[Button[Any]] = []
    for index, card in enumerate(player.hand):
        enabled = f"trade:{index}" in legal and not disabled
        trade_buttons.append(
            _PanelButton(
                game_id=game_id,
                key=f"trade:{index}",
                action=f"trade:{index}",
                emoji=_card_emoji(card),
                style=ButtonStyle.secondary,
                disabled=not enabled,
            )
        )
    components.append(ActionRow(*trade_buttons))

    if "discard" in legal:
        components.append(
            ActionRow(
                _PanelButton(
                    game_id=game_id,
                    key="discard",
                    action="discard",
                    label="Discard all",
                    style=ButtonStyle.danger,
                    disabled=disabled,
                )
            )
        )
    return components


class PortauView(DesignerView):
    """Persistent: the shared open-hand board, resolved from the database."""

    def __init__(
        self,
        snapshot: GameSnapshot,
        services: "ServiceContainer",
        *,
        seat: int | None = None,
        client: discord.Client | None = None,
        joker_index: int | None = None,
        display_state: PortauState | None = None,
        animated_board: frozenset[int] = frozenset(),
        animated_hands: frozenset[tuple[int, int]] = frozenset(),
        revealing: bool = False,
        turn_seat: int | None = None,
    ) -> None:
        super().__init__(timeout=None)
        self.snapshot = snapshot
        self.services = services
        self.seat = seat
        self.client = client
        self.joker_index = joker_index
        self.animated_board = animated_board
        self.animated_hands = animated_hands
        self.revealing = revealing
        self.turn_seat = turn_seat
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)
        self.engine = cast(PortauEngine, services.game.engine(snapshot.game.kind))
        state = display_state if display_state is not None else services.game.state(snapshot.game)
        self.state = state if isinstance(state, PortauState) else None
        active = snapshot.game.status is GameStatus.ACTIVE and self.state is not None
        interactive = active and not revealing
        solo = self.meta.players == 1
        group_dm = not solo and snapshot.game.guild_id is None
        marker_seat = turn_seat if turn_seat is not None else (self.state.turn if active and self.state is not None else None)

        headline = None if revealing else result_text(snapshot)
        components: list[Any] = []
        if headline is not None:
            components.append(TextDisplay(headline))
        if self.state is not None:
            for player_seat in (0, 1):
                player = self.state.players[player_seat]
                label, avatar = _seat_label(snapshot, player_seat, client)
                text = _hand_text(
                    player,
                    label,
                    turn=marker_seat == player_seat,
                    seat=player_seat,
                    animated=animated_hands,
                )
                if avatar is not None:
                    components.append(Section(TextDisplay(text), accessory=Thumbnail(url=avatar)))
                else:
                    components.append(TextDisplay(text))
            components.append(TextDisplay(_board_text(self.state, animated_board)))
        else:
            components.append(TextDisplay("The board could not be loaded."))

        if solo or group_dm:
            if self.state is not None:
                action_seat = 0 if solo else (marker_seat if marker_seat is not None else self.state.turn)
                legal = _display_legal_actions(self.state, self.engine, action_seat)
                components.extend(
                    _action_components(
                        state=self.state,
                        seat=action_seat,
                        game_id=str(self.game_id),
                        legal=legal,
                        joker_index=self.joker_index if interactive else None,
                        disabled=not interactive,
                    )
                )
                if group_dm:
                    components.append(ActionRow(_ResignButton(str(self.game_id), disabled=not interactive)))
            if solo and snapshot.game.status is GameStatus.FINISHED:
                components.append(ActionRow(_AgainButton(str(self.game_id), disabled=revealing)))
        else:
            components.append(
                ActionRow(
                    _OpenHandButton(str(self.game_id), disabled=not interactive),
                    _ResignButton(str(self.game_id), disabled=not interactive),
                )
            )

        if revealing:
            subtitle = "-# Revealing…"
        elif active and self.state is not None:
            turn_user = next(
                (player.user_id for player in snapshot.players if player.seat == self.state.turn),
                None,
            )
            pot = snapshot.game.bet * len(snapshot.players)
            if solo:
                subtitle = f"-# {emojis.TURN_ARROW} Free practice · your move."
            elif turn_user is not None:
                money = f"Pot: {pot:,} eddies" if pot else "Free table"
                subtitle = f"-# {emojis.TURN_ARROW} <@{turn_user}> to move · {money}"
            else:
                subtitle = "-# Table in progress."
        elif snapshot.game.status is GameStatus.FINISHED:
            subtitle = "-# Game over."
        else:
            subtitle = "-# This table is no longer active."

        self.add_item(
            generate_container(
                title=f"## {emojis.PORTAU_LOGO} {self.meta.name}",
                subtitle=subtitle,
                components=components,
                color=SColor.SONGBIRD,
                delete_button=False,
            )
        )

    async def open_hand(self, interaction: Interaction) -> None:
        user = interaction.user
        if user is None:
            return
        await interaction.response.defer(ephemeral=True)
        try:
            snapshot = await self.services.game.get(self.game_id)
        except Exception:
            logger.exception(
                "Failed to load a Portau hand",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That hand could not be loaded.", ephemeral=True)
            return
        if snapshot is None:
            await interaction.followup.send("That game is no longer open.", ephemeral=True)
            return
        if not any(player.user_id == user.id for player in snapshot.players):
            await interaction.followup.send("You are not playing this game.", ephemeral=True)
            return
        if snapshot.game.status is not GameStatus.ACTIVE:
            await interaction.followup.send("That game is already over.", ephemeral=True)
            return
        await interaction.followup.send(
            view=PortauHandView(snapshot, self.services, user_id=user.id),
            ephemeral=True,
        )

    async def act(self, interaction: Interaction, action: str) -> None:
        user = interaction.user
        if user is None:
            return
        if action.startswith("choose:"):
            try:
                index = int(action.removeprefix("choose:"))
            except ValueError:
                await interaction.response.send_message("Choose a card first.", ephemeral=True)
                return
            await interaction.response.defer()
            await interaction.edit_original_response(
                view=PortauView(
                    self.snapshot,
                    self.services,
                    seat=self.seat,
                    client=interaction.client,
                    joker_index=index,
                )
            )
            return
        if action == "cancel_choose":
            await interaction.response.defer()
            await interaction.edit_original_response(
                view=PortauView(
                    self.snapshot,
                    self.services,
                    seat=self.seat,
                    client=interaction.client,
                )
            )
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
                    lambda board_seat: PortauView(current, self.services, seat=board_seat, client=interaction.client),
                )
            return
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to apply a Portau board action",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That move could not be applied.", ephemeral=True)
            return

        if action != "resign" and self.state is not None:
            await _animate_action(
                interaction,
                old_state=self.state,
                snapshot=snapshot,
                services=self.services,
                action=action,
                seat=self.state.turn,
                client=interaction.client,
            )
        else:
            await refresh_boards(
                interaction,
                snapshot,
                lambda board_seat: PortauView(snapshot, self.services, seat=board_seat, client=interaction.client),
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
                "Failed to start another Portau game",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That game could not be restarted.", ephemeral=True)
            return

        try:
            snapshot = await animate_portau_start(
                interaction,
                snapshot,
                self.services,
                client=interaction.client,
                opening=True,
            )
        except Exception:
            logger.exception(
                "Failed to reveal another Portau game",
                user_id=user.id,
                username=user.name,
                game_id=str(snapshot.game.game_id),
            )
        await interaction.edit_original_response(view=PortauView(snapshot, self.services, client=interaction.client))


class PortauHandView(DesignerView):
    """Ephemeral: one player's action panel for the currently open hand."""

    def __init__(
        self,
        snapshot: GameSnapshot,
        services: "ServiceContainer",
        *,
        user_id: int,
        joker_index: int | None = None,
    ) -> None:
        super().__init__(timeout=_PANEL_TIMEOUT)
        self.snapshot = snapshot
        self.services = services
        self.user_id = user_id
        self.joker_index = joker_index
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)
        self.engine = cast(PortauEngine, services.game.engine(snapshot.game.kind))
        state = services.game.state(snapshot.game)
        self.state = state if isinstance(state, PortauState) else None
        self.seat = next(
            (player.seat for player in snapshot.players if player.user_id == user_id),
            None,
        )
        active = snapshot.game.status is GameStatus.ACTIVE and self.state is not None
        my_turn = active and self.state is not None and self.seat is not None and self.state.turn == self.seat
        legal = (
            _display_legal_actions(self.state, self.engine, self.seat)
            if self.state is not None and self.seat is not None
            else set()
        )

        components: list[Any] = []
        if self.state is None or self.seat is None:
            components.append(TextDisplay("That hand could not be loaded."))
        else:
            player = self.state.players[self.seat]
            trades = "trade" if player.trades_left == 1 else "trades"
            cards = _card_row(player.hand, self.seat)
            components.append(TextDisplay(f"**Your hand** · **{player.score} pts** · {player.trades_left} {trades} left\n{cards}"))
            if not active:
                components.append(TextDisplay(result_text(snapshot) or "-# Game over."))
            elif not my_turn:
                other = next(
                    (candidate for candidate in snapshot.players if candidate.seat != self.seat),
                    None,
                )
                if other is not None:
                    components.append(TextDisplay(f"-# {emojis.TURN_ARROW} Waiting for <@{other.user_id}> to move."))
                else:
                    components.append(TextDisplay(f"-# {emojis.TURN_ARROW} Waiting for the bot."))
            components.extend(
                _action_components(
                    state=self.state,
                    seat=self.seat,
                    game_id=str(self.game_id),
                    legal=legal,
                    joker_index=self.joker_index if my_turn else None,
                    disabled=not my_turn,
                )
            )
        components.append(
            ActionRow(
                _PanelButton(
                    game_id=str(self.game_id),
                    key="refresh",
                    action="refresh",
                    label="Refresh",
                )
            )
        )

        if active and my_turn:
            subtitle = "-# Play a card, or spend 1 point to trade one."
        elif active:
            subtitle = "-# Waiting for the other player."
        elif snapshot.game.status is GameStatus.FINISHED:
            subtitle = "-# Game over."
        else:
            subtitle = "-# This table is no longer active."

        self.add_item(
            generate_container(
                title=f"## {emojis.PORTAU_LOGO} Portau · Your hand",
                subtitle=subtitle,
                components=components,
                color=SColor.SONGBIRD,
                delete_button=False,
            )
        )

    async def act(self, interaction: Interaction, action: str) -> None:
        user = interaction.user
        if user is None:
            return
        if user.id != self.user_id:
            await interaction.response.send_message("That hand panel is not yours.", ephemeral=True)
            return

        if action == "refresh":
            await interaction.response.defer()
            try:
                current = await self.services.game.get(self.game_id)
            except Exception:
                logger.exception(
                    "Failed to refresh a Portau hand",
                    user_id=user.id,
                    username=user.name,
                    game_id=str(self.game_id),
                )
                await interaction.followup.send("That hand could not be refreshed.", ephemeral=True)
                return
            if current is None:
                await interaction.followup.send("That game is no longer available.", ephemeral=True)
                return
            await interaction.edit_original_response(view=PortauHandView(current, self.services, user_id=self.user_id))
            return

        if action.startswith("choose:"):
            try:
                index = int(action.removeprefix("choose:"))
            except ValueError:
                await interaction.response.send_message("Choose a card first.", ephemeral=True)
                return
            await interaction.response.defer()
            await interaction.edit_original_response(
                view=PortauHandView(
                    self.snapshot,
                    self.services,
                    user_id=self.user_id,
                    joker_index=index,
                )
            )
            return
        if action == "cancel_choose":
            await interaction.response.defer()
            await interaction.edit_original_response(view=PortauHandView(self.snapshot, self.services, user_id=self.user_id))
            return

        await interaction.response.defer()
        try:
            snapshot = await self.services.game.play(self.game_id, user.id, action)
        except StaleMove as error:
            await interaction.followup.send(str(error), ephemeral=True)
            current = await self.services.game.get(self.game_id)
            if current is not None:
                await refresh_boards(
                    interaction,
                    current,
                    lambda board_seat: PortauView(current, self.services, seat=board_seat, client=interaction.client),
                )
                await interaction.edit_original_response(view=PortauHandView(current, self.services, user_id=self.user_id))
            return
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to apply a Portau hand action",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That move could not be applied.", ephemeral=True)
            return

        if self.state is not None and self.seat is not None:
            await _animate_action(
                interaction,
                old_state=self.state,
                snapshot=snapshot,
                services=self.services,
                action=action,
                seat=self.seat,
                client=interaction.client,
            )
        else:
            await refresh_boards(
                interaction,
                snapshot,
                lambda board_seat: PortauView(snapshot, self.services, seat=board_seat, client=interaction.client),
            )
        await interaction.edit_original_response(view=PortauHandView(snapshot, self.services, user_id=self.user_id))


def _reveal_builder(
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    client: discord.Client | None,
    stage: _RevealStage,
) -> Callable[[int | None], BaseView]:
    def build(board_seat: int | None) -> BaseView:
        return PortauView(
            snapshot,
            services,
            seat=board_seat,
            client=client,
            display_state=stage.state,
            animated_board=stage.animated_board,
            animated_hands=stage.animated_hands,
            revealing=True,
            turn_seat=stage.turn_seat,
        )

    return build


async def _animate_action(
    interaction: Interaction,
    *,
    old_state: PortauState,
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    action: str,
    seat: int,
    client: discord.Client | None,
) -> None:
    new_state = services.game.state(snapshot.game)
    stages: list[_RevealStage] = []
    if isinstance(new_state, PortauState):
        engine = cast(PortauEngine, services.game.engine(snapshot.game.kind))
        try:
            mid_state = PortauEngine.act(engine, old_state, seat, action)
        except GameError:
            mid_state = None
        if mid_state is not None:
            stages = _human_stages(old_state, mid_state, action, seat)
            if isinstance(engine, SoloPortauEngine) and mid_state.turn == 1 and not board_full(mid_state.board):
                steps = engine.bot_turn_steps(mid_state)
                stages.extend(_bot_stages(mid_state, steps))

    for stage in stages:
        await refresh_boards(interaction, snapshot, _reveal_builder(snapshot, services, client, stage))
        await sleep(CARD_DELAY)

    await refresh_boards(
        interaction,
        snapshot,
        lambda board_seat: PortauView(snapshot, services, seat=board_seat, client=client),
    )


async def animate_portau_start(
    interaction: Interaction,
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    client: discord.Client | None,
    opening: bool = True,
) -> GameSnapshot:
    """Show the opening flip, then resolve a pending solo bot turn if there is one."""
    engine = cast(PortauEngine, services.game.engine(snapshot.game.kind))
    state = services.game.state(snapshot.game)
    if not isinstance(state, PortauState):
        return snapshot

    if opening:
        stage = _initial_stage(state)
        await refresh_boards(interaction, snapshot, _reveal_builder(snapshot, services, client, stage))
        await sleep(CARD_DELAY)

    if snapshot.game.kind == SOLO_KIND and state.turn == 1 and isinstance(engine, SoloPortauEngine):
        player_id = snapshot.players[0].user_id if snapshot.players else None
        if player_id is None:
            return snapshot
        updated = await services.game.play(snapshot.game.game_id, player_id, "auto")
        steps = engine.bot_turn_steps(state)
        for stage in _bot_stages(state, steps):
            await refresh_boards(interaction, updated, _reveal_builder(updated, services, client, stage))
            await sleep(CARD_DELAY)
        return updated

    return snapshot


def build_view(
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    seat: int | None = None,
    client: discord.Client | None = None,
) -> BaseView:
    return PortauView(snapshot, services, seat=seat, client=client)
