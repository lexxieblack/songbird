"""Per-member role snapshots for members who leave and rejoin."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from songbird.db.session import Database

RETENTION_DAYS = 30


class MemberRolesService:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def record(self, guild_id: int, user_id: int, role_ids: Sequence[int]) -> None:
        async with self.db.session() as repos:
            await repos.guild_member_roles.record(guild_id, user_id, role_ids)

    async def take(self, guild_id: int, user_id: int) -> list[int] | None:
        """Consume a snapshot on rejoin; expired snapshots are deleted and ignored."""
        async with self.db.session() as repos:
            snapshot = await repos.guild_member_roles.take(guild_id, user_id)

        if snapshot is None or snapshot.left_at < datetime.now(UTC) - timedelta(days=RETENTION_DAYS):
            return None
        return list(snapshot.role_ids)

    async def count_for_guild(self, guild_id: int) -> int:
        async with self.db.session() as repos:
            return await repos.guild_member_roles.count_for_guild(guild_id)

    async def forget_guild(self, guild_id: int) -> int:
        async with self.db.session() as repos:
            return await repos.guild_member_roles.delete_for_guild(guild_id)

    async def forget_user(self, user_id: int) -> int:
        async with self.db.session() as repos:
            return await repos.guild_member_roles.delete_for_user(user_id)

    async def purge_expired(self, days: int = RETENTION_DAYS) -> int:
        cutoff = datetime.now(UTC) - timedelta(days=days)
        async with self.db.session() as repos:
            return await repos.guild_member_roles.delete_before(cutoff)
