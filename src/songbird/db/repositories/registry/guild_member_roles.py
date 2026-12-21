from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.guild_member_roles import GuildMemberRoles, guild_member_roles_table


@dataclass
class GuildMemberRolesRepository:
    session: AsyncSession

    async def record(self, guild_id: int, user_id: int, role_ids: Sequence[int]) -> GuildMemberRoles:
        """Create or refresh a snapshot; the latest leave wins."""
        stmt = (
            pg_insert(guild_member_roles_table)
            .values(guild_id=guild_id, user_id=user_id, role_ids=list(role_ids))
            .on_conflict_do_update(
                index_elements=[guild_member_roles_table.c.guild_id, guild_member_roles_table.c.user_id],
                set_={"role_ids": list(role_ids), "left_at": func.now()},
            )
            .returning(guild_member_roles_table)
        )
        result = await self.session.execute(stmt)
        return GuildMemberRoles.model_validate(result.mappings().one())

    async def take(self, guild_id: int, user_id: int) -> GuildMemberRoles | None:
        """Return and delete a snapshot in one statement, so a rejoin restores once."""
        stmt = (
            delete(guild_member_roles_table)
            .where(
                guild_member_roles_table.c.guild_id == guild_id,
                guild_member_roles_table.c.user_id == user_id,
            )
            .returning(guild_member_roles_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return GuildMemberRoles.model_validate(row) if row is not None else None

    async def count_for_guild(self, guild_id: int) -> int:
        stmt = select(func.count()).select_from(guild_member_roles_table).where(guild_member_roles_table.c.guild_id == guild_id)
        result = await self.session.execute(stmt)
        return result.scalar_one()

    async def delete_for_guild(self, guild_id: int) -> int:
        stmt = (
            delete(guild_member_roles_table)
            .where(guild_member_roles_table.c.guild_id == guild_id)
            .returning(guild_member_roles_table.c.guild_id)
        )
        result = await self.session.execute(stmt)
        return len(result.scalars().all())

    async def delete_for_user(self, user_id: int) -> int:
        stmt = (
            delete(guild_member_roles_table)
            .where(guild_member_roles_table.c.user_id == user_id)
            .returning(guild_member_roles_table.c.guild_id)
        )
        result = await self.session.execute(stmt)
        return len(result.scalars().all())

    async def delete_before(self, cutoff: datetime) -> int:
        stmt = (
            delete(guild_member_roles_table)
            .where(guild_member_roles_table.c.left_at < cutoff)
            .returning(guild_member_roles_table.c.guild_id)
        )
        result = await self.session.execute(stmt)
        return len(result.scalars().all())
