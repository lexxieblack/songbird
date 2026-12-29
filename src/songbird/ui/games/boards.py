"""Re-render every stored board message after a committed game change."""

from collections.abc import Callable

import discord
from discord import PartialEmoji
from discord.ui import BaseView

from songbird.db.models.games.game import GameSnapshot, GameStatus, Outcome
from songbird.utils import emojis
from songbird.utils.logging import get_logger

logger = get_logger(__name__)


def turn_marker(is_turn: bool) -> PartialEmoji:
    """The active player gets the arrow; every other seat gets the blank block."""
    return emojis.TURN_ARROW if is_turn else emojis.BLANK_BLOCK


def result_text(snapshot: GameSnapshot) -> str | None:
    """The finished board's outcome: the loser's flag above the winner's crown.

    Every versus renderer shows this instead of the engine's colour-only win
    line, so the result names the players and reads the same across games.
    """
    if snapshot.game.status is not GameStatus.FINISHED:
        return None

    outcomes = {player.seat: player.outcome for player in snapshot.players}
    users = {player.seat: player.user_id for player in snapshot.players}
    winners = [seat for seat, outcome in outcomes.items() if outcome is Outcome.WIN]
    losers = [seat for seat, outcome in outcomes.items() if outcome in {Outcome.LOSS, Outcome.FORFEIT}]

    if winners:
        winner = winners[0]
        if len(users) == 1:
            return "**🏳️ You lose.**" if losers else "**👑 You win.**"
        if not losers:
            return f"**👑 <@{users[winner]}> wins.**"
        loser = losers[0]
        verb = "forfeited" if outcomes[loser] is Outcome.FORFEIT else "loses"
        return f"**🏳️ <@{users[loser]}> {verb}.**\n**👑 <@{users[winner]}> wins.**"
    if outcomes and all(outcome is Outcome.DRAW for outcome in outcomes.values()):
        return "**🤝 It is a draw.**"
    if len(users) == 1:
        return "**🏳️ You lose.**"
    return "**Game over.**"


async def refresh_boards(
    interaction: discord.Interaction,
    snapshot: GameSnapshot,
    builder: Callable[[int | None], BaseView],
) -> None:
    """Edit each board the game is rendered on, starting with the clicked message.

    State is already committed when this runs, so a failed edit is logged and
    the game is left alone. `builder` receives each board's seat, which matters
    for hidden-information games in DMs.
    """
    current = interaction.message.id if interaction.message is not None else None
    for board in snapshot.boards:
        view = builder(board.seat)
        if board.message_id == current:
            await interaction.edit_original_response(view=view, content=None)
            continue

        try:
            channel = interaction.client.get_channel(board.channel_id)
            if channel is None:
                channel = await interaction.client.fetch_channel(board.channel_id)
            if not isinstance(channel, discord.abc.Messageable):
                continue
            message = await channel.fetch_message(board.message_id)
            await message.edit(view=view, content=None)
        except discord.HTTPException as error:
            logger.warning(
                "Failed to refresh a game board",
                game_id=str(snapshot.game.game_id),
                channel_id=board.channel_id,
                message_id=board.message_id,
                status=error.status,
                code=error.code,
            )
