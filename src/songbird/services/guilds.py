"""Guild registry lifecycle."""

from structlog import BoundLogger

from songbird.db.models.registry.guild import Guild
from songbird.db.session import Database
from songbird.utils.logging import get_logger


class GuildService:
    def __init__(self, db: Database, logger: BoundLogger | None = None) -> None:
        self.db = db
        self.logger = logger or get_logger(__name__)

    async def sync(self, current_guild_ids: set[int]) -> None:
        async with self.db.session() as repos:
            known = {guild.guild_id for guild in await repos.guilds.list_all()}
            await repos.guilds.mark_joined_many(current_guild_ids)
            await repos.guilds.mark_left_many(known - current_guild_ids)

    async def joined(self, guild_id: int) -> Guild:
        async with self.db.session() as repos:
            return await repos.guilds.mark_joined(guild_id)

    async def left(self, guild_id: int) -> bool:
        async with self.db.session() as repos:
            return await repos.guilds.mark_left(guild_id)
