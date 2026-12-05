from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.guild import Guild, guild_table


@dataclass
class GuildRepository:
    session: AsyncSession

    async def mark_joined(self, guild_id: int) -> Guild:
        """Insert the guild, or clear ``left_at`` only if it is returning."""
        stmt = (
            pg_insert(guild_table)
            .values(guild_id=guild_id)
            .on_conflict_do_update(
                index_elements=[guild_table.c.guild_id],
                set_={"left_at": None},
                where=guild_table.c.left_at.is_not(None),
            )
            .returning(guild_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is not None:
            return Guild.model_validate(row)

        # Already active: the conflict WHERE filtered the no-op update, so read the row.
        guild = await self.find(guild_id)
        if guild is None:
            raise RuntimeError(f"guild {guild_id} disappeared during upsert")
        return guild

    async def mark_joined_many(self, guild_ids: Collection[int]) -> None:
        if not guild_ids:
            return

        stmt = (
            pg_insert(guild_table)
            .values([{"guild_id": guild_id} for guild_id in guild_ids])
            .on_conflict_do_update(
                index_elements=[guild_table.c.guild_id],
                set_={"left_at": None},
                where=guild_table.c.left_at.is_not(None),
            )
        )
        await self.session.execute(stmt)

    async def mark_left(self, guild_id: int) -> bool:
        """Record a leave without overwriting an already-recorded one."""
        stmt = (
            update(guild_table)
            .where(guild_table.c.guild_id == guild_id, guild_table.c.left_at.is_(None))
            .values(left_at=func.now())
            .returning(guild_table.c.guild_id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def mark_left_many(self, guild_ids: Collection[int]) -> None:
        if not guild_ids:
            return

        stmt = (
            update(guild_table)
            .where(guild_table.c.guild_id.in_(guild_ids), guild_table.c.left_at.is_(None))
            .values(left_at=func.now())
        )
        await self.session.execute(stmt)

    async def find(self, guild_id: int) -> Guild | None:
        stmt = select(guild_table).where(guild_table.c.guild_id == guild_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return Guild.model_validate(row) if row is not None else None

    async def list_left(self) -> list[Guild]:
        stmt = select(guild_table).where(guild_table.c.left_at.is_not(None)).order_by(guild_table.c.left_at)
        result = await self.session.execute(stmt)
        return [Guild.model_validate(row) for row in result.mappings()]

    async def list_all(self) -> list[Guild]:
        stmt = select(guild_table).order_by(guild_table.c.guild_id)
        result = await self.session.execute(stmt)
        return [Guild.model_validate(row) for row in result.mappings()]
