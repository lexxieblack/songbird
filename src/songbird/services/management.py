"""Owner-level management: who may use the bot at all."""

from typing import TYPE_CHECKING

from cachetools import TTLCache
from structlog import BoundLogger

from songbird.db.models.management.audit_log import AuditLogAction, CreateAuditLog
from songbird.db.models.management.guild_ban import GuildBan
from songbird.db.models.management.user_ban import UserBan
from songbird.db.session import Database
from songbird.utils.logging import get_logger

if TYPE_CHECKING:
    from songbird.services.games.game import GameService


class ManagementService:
    """Bot-owner ban management with an in-memory TTL cache."""

    def __init__(
        self,
        db: Database,
        games: "GameService | None" = None,
        logger: BoundLogger | None = None,
    ) -> None:
        self.db = db
        self.games = games
        self.logger = logger or get_logger(__name__)
        self._user_cache: TTLCache[int, bool] = TTLCache[int, bool](maxsize=1024, ttl=60)
        self._guild_cache: TTLCache[int, bool] = TTLCache[int, bool](maxsize=1024, ttl=60)

    async def is_user_banned(self, user_id: int) -> bool:
        cached = self._user_cache.get(user_id)
        if cached is not None:
            return cached

        async with self.db.session() as repos:
            banned = await repos.user_bans.is_banned(user_id)

        self._user_cache[user_id] = banned
        return banned

    async def is_guild_banned(self, guild_id: int) -> bool:
        cached = self._guild_cache.get(guild_id)
        if cached is not None:
            return cached

        async with self.db.session() as repos:
            banned = await repos.guild_bans.is_banned(guild_id)

        self._guild_cache[guild_id] = banned
        return banned

    async def ban_user(self, *, actor_id: int, user_id: int, reason: str | None = None) -> UserBan:
        if self.games is not None:
            await self.games.abandon_for_user(user_id)

        async with self.db.session() as repos:
            ban = await repos.user_bans.create_ban(user_id, reason)
            await repos.audit.create(
                CreateAuditLog(
                    action=AuditLogAction.USER_BAN,
                    actor_id=actor_id,
                    target_id=user_id,
                    metadata={"reason": reason},
                )
            )
            await repos.users.delete(user_id)
            await repos.guild_member_roles.delete_for_user(user_id)

        self._user_cache[user_id] = True
        return ban

    async def erase_user(self, user_id: int) -> bool:
        """Erase the user and every cascading row; ban and audit records stay."""
        if self.games is not None:
            await self.games.abandon_for_user(user_id)

        async with self.db.session() as repos:
            await repos.guild_member_roles.delete_for_user(user_id)
            return await repos.users.delete(user_id)

    async def unban_user(self, *, actor_id: int, user_id: int) -> bool:
        async with self.db.session() as repos:
            deleted = await repos.user_bans.delete_ban(user_id)
            if deleted:
                await repos.audit.create(
                    CreateAuditLog(
                        action=AuditLogAction.USER_UNBAN,
                        actor_id=actor_id,
                        target_id=user_id,
                    )
                )

        if deleted:
            self._user_cache.pop(user_id, None)
        return deleted

    async def ban_guild(self, *, actor_id: int, guild_id: int, reason: str | None = None) -> GuildBan:
        async with self.db.session() as repos:
            ban = await repos.guild_bans.create_ban(guild_id, reason)
            await repos.audit.create(
                CreateAuditLog(
                    action=AuditLogAction.GUILD_BAN,
                    actor_id=actor_id,
                    target_id=guild_id,
                    metadata={"reason": reason},
                )
            )
            await repos.conversations.delete_for_guild(guild_id)

        self._guild_cache[guild_id] = True
        return ban

    async def unban_guild(self, *, actor_id: int, guild_id: int) -> bool:
        async with self.db.session() as repos:
            deleted = await repos.guild_bans.delete_ban(guild_id)
            if deleted:
                await repos.audit.create(
                    CreateAuditLog(
                        action=AuditLogAction.GUILD_UNBAN,
                        actor_id=actor_id,
                        target_id=guild_id,
                    )
                )

        if deleted:
            self._guild_cache.pop(guild_id, None)
        return deleted

    async def list_user_bans(self) -> list[UserBan]:
        async with self.db.session() as repos:
            return await repos.user_bans.list_bans()

    async def list_guild_bans(self) -> list[GuildBan]:
        async with self.db.session() as repos:
            return await repos.guild_bans.list_bans()

    async def banned_guild_ids(self) -> set[int]:
        async with self.db.session() as repos:
            return await repos.guild_bans.list_guild_ids()
