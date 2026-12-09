"""Restore game views on boot and sweep overdue tables."""

from datetime import UTC, datetime

import discord
from discord.abc import Messageable
from discord.ext import tasks

from songbird.bot import SongbirdBot
from songbird.db.models.games.game import BoardLocation, GameSnapshot
from songbird.ui.games import RENDERERS
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

_EXPIRED = discord.Embed(
    title="Game expired",
    description="This table timed out. Any stakes were refunded.",
    colour=discord.Colour.orange(),
)


def load_games_listener(bot: SongbirdBot) -> None:
    restored = False

    async def restore() -> None:
        try:
            snapshots = await bot.services.game.open_games()
        except Exception:
            logger.exception("Failed to load open games for restore")
            return

        for snapshot in snapshots:
            renderer = RENDERERS.get(snapshot.game.kind)
            if renderer is None:
                logger.warning("No renderer for restored game", kind=snapshot.game.kind, game_id=str(snapshot.game.game_id))
                continue
            for board in snapshot.boards:
                try:
                    view = renderer(snapshot, bot.services, seat=board.seat)
                    bot.add_view(view, message_id=board.message_id)
                except Exception:
                    logger.exception(
                        "Failed to restore game view",
                        kind=snapshot.game.kind,
                        game_id=str(snapshot.game.game_id),
                        message_id=board.message_id,
                    )

        if snapshots:
            logger.info("Restored open games", count=len(snapshots))

    async def edit_expired(snapshot: GameSnapshot) -> None:
        for board in snapshot.boards:
            await _mark_expired(bot, snapshot, board)

    async def sweep() -> None:
        now = datetime.now(UTC)
        try:
            expired = await bot.services.game.expire_due(now)
        except Exception:
            logger.exception("Game expiry sweep failed")
            expired = []
        for snapshot in expired:
            await edit_expired(snapshot)

        try:
            await bot.services.game.prune(now)
        except Exception:
            logger.exception("Game retention sweep failed")

    @tasks.loop(minutes=5)
    async def sweep_loop() -> None:
        await sweep()

    @bot.listen()
    async def on_ready() -> None:
        nonlocal restored
        if not restored:
            restored = True
            await restore()
        # on_ready fires again on reconnect; starting a running loop raises RuntimeError.
        if not sweep_loop.is_running():
            sweep_loop.start()


async def _mark_expired(bot: SongbirdBot, snapshot: GameSnapshot, board: BoardLocation) -> None:
    channel = bot.get_channel(board.channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(board.channel_id)
        except discord.HTTPException:
            logger.warning(
                "Expired game board channel is gone",
                game_id=str(snapshot.game.game_id),
                channel_id=board.channel_id,
            )
            return

    if not isinstance(channel, Messageable):
        logger.warning(
            "Expired game board channel cannot carry messages",
            game_id=str(snapshot.game.game_id),
            channel_id=board.channel_id,
        )
        return

    try:
        message = await channel.fetch_message(board.message_id)
        await message.edit(embed=_EXPIRED, view=None)
    except discord.NotFound:
        pass
    except discord.HTTPException:
        logger.warning(
            "Failed to edit expired game board",
            game_id=str(snapshot.game.game_id),
            channel_id=board.channel_id,
            message_id=board.message_id,
        )
