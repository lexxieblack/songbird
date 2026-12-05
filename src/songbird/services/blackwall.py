"""Per-guild blackwall configuration and punishment bookkeeping."""

from cachetools import TTLCache
from structlog import BoundLogger

from songbird.db.models.management.audit_log import (
    BLACKWALL_PUNISHMENT_ACTIONS,
    AuditLogAction,
    CreateAuditLog,
)
from songbird.db.models.management.blackwall import (
    Blackwall,
    BlackwallPunishment,
    CreateBlackwall,
    UpdateBlackwall,
)
from songbird.db.session import Database
from songbird.utils.logging import get_logger


class BlackwallService:
    def __init__(self, db: Database, logger: BoundLogger | None = None) -> None:
        self.db = db
        self.logger = logger or get_logger(__name__)
        self._cache: TTLCache[int, Blackwall | None] = TTLCache[int, Blackwall | None](maxsize=1024, ttl=30)

    async def find(self, guild_id: int) -> Blackwall | None:
        # Negative results are cached too: unconfigured guilds would otherwise query on every message.
        if guild_id in self._cache:
            return self._cache[guild_id]

        async with self.db.session() as repos:
            blackwall = await repos.blackwall.find(guild_id)

        self._cache[guild_id] = blackwall
        return blackwall

    async def create(
        self,
        guild_id: int,
        *,
        channel_id: int | None = None,
        log_channel_id: int | None = None,
        whitelisted_roles: list[int] | None = None,
    ) -> Blackwall:
        config = CreateBlackwall(
            guild_id=guild_id,
            channel_id=channel_id,
            log_channel_id=log_channel_id,
            whitelisted_roles=tuple(whitelisted_roles or []),
        )
        async with self.db.session() as repos:
            blackwall = await repos.blackwall.create(config)

        self._cache[guild_id] = blackwall
        return blackwall

    async def update(self, guild_id: int, patch: UpdateBlackwall) -> Blackwall:
        async with self.db.session() as repos:
            blackwall = await repos.blackwall.update(guild_id, patch)

        self._cache[guild_id] = blackwall
        return blackwall

    async def count_punishments(self, guild_id: int) -> int:
        async with self.db.session() as repos:
            return await repos.audit.count(guild_id, BLACKWALL_PUNISHMENT_ACTIONS)

    async def record_punishment(
        self,
        *,
        target_id: int,
        guild_id: int,
        channel_id: int,
        punishment: BlackwallPunishment,
    ) -> None:
        async with self.db.session() as repos:
            await repos.audit.create(
                CreateAuditLog(
                    action=AuditLogAction(f"blackwall_{punishment.value}"),
                    target_id=target_id,
                    guild_id=guild_id,
                    channel_id=channel_id,
                    metadata={"punishment": punishment.value},
                )
            )
