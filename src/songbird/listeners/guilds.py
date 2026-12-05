import discord

from songbird.bot import SongbirdBot
from songbird.utils.logging import get_logger

logger = get_logger(__name__)


def load_guild_listener(bot: SongbirdBot) -> None:
    @bot.listen()
    async def on_guild_join(guild: discord.Guild) -> None:
        await bot.services.guilds.joined(guild.id)

    @bot.listen()
    async def on_guild_remove(guild: discord.Guild) -> None:
        await bot.services.guilds.left(guild.id)
