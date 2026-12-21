from dataclasses import dataclass

from sqlalchemy import delete, exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.management.exceptions import GuildBanAlreadyExistsError
from songbird.db.models.management.guild_ban import GuildBan, guild_ban_table


@dataclass
class GuildBanRepository:
    session: AsyncSession

    async def create_ban(self, guild_id: int, reason: str | None = None) -> GuildBan:
        stmt = (
            pg_insert(guild_ban_table)
            .values(guild_id=guild_id, reason=reason)
            .on_conflict_do_nothing(index_elements=[guild_ban_table.c.guild_id])
            .returning(guild_ban_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is None:
            raise GuildBanAlreadyExistsError(data={"guild_id": guild_id})
        return GuildBan.model_validate(row)

    async def is_banned(self, guild_id: int) -> bool:
        stmt = select(exists().where(guild_ban_table.c.guild_id == guild_id))
        result = await self.session.execute(stmt)
        return bool(result.scalar_one())

    async def delete_ban(self, guild_id: int) -> bool:
        stmt = delete(guild_ban_table).where(guild_ban_table.c.guild_id == guild_id).returning(guild_ban_table.c.guild_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def list_bans(self) -> list[GuildBan]:
        stmt = select(guild_ban_table).order_by(guild_ban_table.c.created_at.desc(), guild_ban_table.c.guild_id.desc())
        result = await self.session.execute(stmt)
        return [GuildBan.model_validate(row) for row in result.mappings()]

    async def list_guild_ids(self) -> set[int]:
        stmt = select(guild_ban_table.c.guild_id)
        result = await self.session.execute(stmt)
        return set(result.scalars())
