"""Composed per-guild settings with a short TTL cache for hot listeners."""

from cachetools import TTLCache
from structlog import BoundLogger

from songbird.db.models.registry.guild_settings_ai import (
    GuildSettingsAI,
    UpdateGuildSettingsAI,
)
from songbird.db.models.registry.guild_settings_logging import (
    GuildSettingsLogging,
    UpdateGuildSettingsLogging,
)
from songbird.db.session import Database
from songbird.models.server_settings import AISettings, LoggingSettings, ServerSettings
from songbird.utils.logging import get_logger


class ServerSettingsService:
    def __init__(self, db: Database, logger: BoundLogger | None = None) -> None:
        self.db = db
        self.logger = logger or get_logger(__name__)
        # Negative results are cached too: guilds that never opened the panel are the common case.
        self._cache: TTLCache[int, ServerSettings] = TTLCache[int, ServerSettings](maxsize=1024, ttl=60)

    def invalidate(self, guild_id: int) -> None:
        self._cache.pop(guild_id, None)

    async def get(self, guild_id: int) -> ServerSettings:
        cached = self._cache.get(guild_id)
        if cached is not None:
            return cached

        async with self.db.session() as repos:
            ai = await repos.guild_settings_ai.find(guild_id)
            logging = await repos.guild_settings_logging.find(guild_id)

        settings = self._compose(ai, logging)
        self._cache[guild_id] = settings
        return settings

    async def ensure(self, guild_id: int) -> ServerSettings:
        async with self.db.session() as repos:
            ai = await repos.guild_settings_ai.ensure(guild_id)
            logging = await repos.guild_settings_logging.ensure(guild_id)

        settings = self._compose(ai, logging)
        self._cache[guild_id] = settings
        return settings

    async def update_ai(self, guild_id: int, patch: UpdateGuildSettingsAI) -> ServerSettings:
        async with self.db.session() as repos:
            ai = await repos.guild_settings_ai.update(guild_id, patch)
            logging = await repos.guild_settings_logging.find(guild_id)

        settings = self._compose(ai, logging)
        self._cache[guild_id] = settings
        return settings

    async def update_logging(self, guild_id: int, patch: UpdateGuildSettingsLogging) -> ServerSettings:
        async with self.db.session() as repos:
            logging = await repos.guild_settings_logging.update(guild_id, patch)
            ai = await repos.guild_settings_ai.find(guild_id)

        settings = self._compose(ai, logging)
        self._cache[guild_id] = settings
        return settings

    async def clear_log_channel(self, guild_id: int, channel_id: int) -> ServerSettings | None:
        """Clear every log column that points at a deleted channel."""
        cached = await self.get(guild_id)
        configured = (
            cached.logging.member_log_channel_id,
            cached.logging.message_log_channel_id,
            cached.logging.voice_log_channel_id,
        )
        if channel_id not in configured:
            return None

        async with self.db.session() as repos:
            logging = await repos.guild_settings_logging.find(guild_id)
            if logging is None:
                return None

            fields: dict[str, int | None] = {}
            if logging.member_log_channel_id == channel_id:
                fields["member_log_channel_id"] = None
            if logging.message_log_channel_id == channel_id:
                fields["message_log_channel_id"] = None
            if logging.voice_log_channel_id == channel_id:
                fields["voice_log_channel_id"] = None

            if not fields:
                return None

            logging = await repos.guild_settings_logging.update(guild_id, UpdateGuildSettingsLogging(**fields))
            ai = await repos.guild_settings_ai.find(guild_id)

        settings = self._compose(ai, logging)
        self._cache[guild_id] = settings
        return settings

    @staticmethod
    def _compose(ai: GuildSettingsAI | None, logging: GuildSettingsLogging | None) -> ServerSettings:
        return ServerSettings(
            ai=AISettings(
                mention_enabled=ai.mention_enabled if ai is not None else True,
                reply_enabled=ai.reply_enabled if ai is not None else True,
            ),
            logging=LoggingSettings(
                member_log_channel_id=logging.member_log_channel_id if logging is not None else None,
                message_log_channel_id=logging.message_log_channel_id if logging is not None else None,
                voice_log_channel_id=logging.voice_log_channel_id if logging is not None else None,
            ),
        )
