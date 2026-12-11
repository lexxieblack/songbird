"""Re-render every stored board message after a committed game change."""

from collections.abc import Callable

import discord
from discord.ui import BaseView
from pydantic import BaseModel

from songbird.db.models.games.game import GameSnapshot, GameStatus, Outcome
from songbird.games.base import Engine
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

_COLOURS = ("🔴", "🟡")


def forfeit_text(
    snapshot: GameSnapshot,
    engine: Engine,
    state: BaseModel,
    marks: tuple[str, str] = _COLOURS,
) -> str | None:
    """A natural win names itself; a forfeit needs a line of its own."""
    if snapshot.game.status is not GameStatus.FINISHED or engine.finish(state) is not None:
        return None

    outcomes = {player.seat: player.outcome for player in snapshot.players}
    winners = [seat for seat, outcome in outcomes.items() if outcome is Outcome.WIN]
    forfeits = [seat for seat, outcome in outcomes.items() if outcome is Outcome.FORFEIT]
    if winners and forfeits:
        return f"**🏳️ {marks[forfeits[0]]} forfeited. {marks[winners[0]]} wins.**"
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
        except discord.HTTPException:
            logger.warning(
                "Failed to refresh a game board",
                game_id=str(snapshot.game.game_id),
                channel_id=board.channel_id,
                message_id=board.message_id,
            )
