"""Restore game views on boot and sweep overdue tables."""

import asyncio
from datetime import UTC, date, datetime
from typing import Any

import discord
from discord.abc import Messageable
from discord.ext import tasks

from songbird.bot import SongbirdBot
from songbird.db.models.games.game import BoardLocation, GameSnapshot, GameStatus
from songbird.ui.games import RENDERERS
from songbird.ui.games.lobby import LobbyView
from songbird.ui.games.transmission import DailyPlayView
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

_EXPIRED = discord.Embed(
    title="Game expired",
    description="This table timed out. Any stakes were refunded.",
    colour=discord.Colour.orange(),
)


def _daily_embed(day: date) -> discord.Embed:
    return discord.Embed(
        title="Daily transmission",
        description=(
            f"### {day.isoformat()}\n"
            "Five letters, six guesses, one UTC day.\n\n"
            "Press **Play** to open today's board. It is private to you."
        ),
        colour=discord.Colour.blurple(),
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

            # An ephemeral solo hand has no stored board; register by custom id so
            # its buttons still resolve after a restart.
            if not snapshot.boards:
                try:
                    bot.add_view(renderer(snapshot, bot.services, client=bot))
                except Exception:
                    logger.exception(
                        "Failed to restore an ephemeral game view",
                        kind=snapshot.game.kind,
                        game_id=str(snapshot.game.game_id),
                    )
                continue

            for board in snapshot.boards:
                try:
                    # A lobby is shared across games; only an active board is the game's own.
                    view: discord.ui.BaseView
                    if snapshot.game.status is GameStatus.LOBBY:
                        view = LobbyView(snapshot, bot.services, seat=board.seat)
                    else:
                        view = renderer(snapshot, bot.services, seat=board.seat, client=bot)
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
            await post_daily(bot, now.date())
        except Exception:
            logger.exception("Daily posting sweep failed")

        try:
            await bot.services.game.prune(now)
        except Exception:
            logger.exception("Game retention sweep failed")

        try:
            await bot.services.daily.prune(now)
        except Exception:
            logger.exception("Daily retention sweep failed")

    @tasks.loop(minutes=5)
    async def sweep_loop() -> None:
        await sweep()

    @bot.listen()
    async def on_ready() -> None:
        nonlocal restored
        if not restored:
            restored = True
            bot.add_view(DailyPlayView(bot.services))
            await restore()
        # on_ready fires again on reconnect; starting a running loop raises RuntimeError.
        if not sweep_loop.is_running():
            sweep_loop.start()


async def post_daily(bot: SongbirdBot, today: date) -> None:
    try:
        targets = await bot.services.daily.post_targets(today)
    except Exception:
        logger.exception("Failed to load daily post targets")
        return

    posted = 0
    for target in targets:
        if target.daily_channel_id is None:
            continue
        guild = bot.get_guild(target.guild_id)
        if guild is None:
            continue

        try:
            channel: Any = guild.get_channel_or_thread(target.daily_channel_id)
            if channel is None:
                channel = await bot.fetch_channel(target.daily_channel_id)
            if not isinstance(channel, Messageable):
                logger.warning(
                    "Daily channel cannot carry messages",
                    guild_id=target.guild_id,
                    channel_id=target.daily_channel_id,
                )
                continue

            await channel.send(
                embed=_daily_embed(today),
                view=DailyPlayView(bot.services),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            await bot.services.daily.mark_posted(target.guild_id, today)
            posted += 1
        except discord.HTTPException:
            logger.warning(
                "Failed to post the daily transmission",
                guild_id=target.guild_id,
                channel_id=target.daily_channel_id,
            )
        await asyncio.sleep(0.25)

    if posted:
        logger.info("Posted daily transmissions", count=posted)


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
