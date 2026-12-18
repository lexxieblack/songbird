from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.exceptions import GuildSettingsNetWatchNotFoundError
from songbird.db.models.registry.guild_settings_netwatch import (
    GuildSettingsNetWatch,
    UpdateGuildSettingsNetWatch,
    guild_settings_netwatch_table,
)


@dataclass
class GuildSettingsNetWatchRepository:
    session: AsyncSession

    async def find(self, guild_id: int) -> GuildSettingsNetWatch | None:
        stmt = select(guild_settings_netwatch_table).where(guild_settings_netwatch_table.c.guild_id == guild_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return GuildSettingsNetWatch.model_validate(row) if row is not None else None

    async def ensure(self, guild_id: int) -> GuildSettingsNetWatch:
        """Create the default row on first use; the guild row must already exist."""
        stmt = (
            pg_insert(guild_settings_netwatch_table)
            .values(guild_id=guild_id)
            .on_conflict_do_nothing(index_elements=[guild_settings_netwatch_table.c.guild_id])
            .returning(guild_settings_netwatch_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is not None:
            return GuildSettingsNetWatch.model_validate(row)

        settings = await self.find(guild_id)
        if settings is None:
            raise GuildSettingsNetWatchNotFoundError(data={"guild_id": guild_id})
        return settings

    async def update(self, guild_id: int, patch: UpdateGuildSettingsNetWatch) -> GuildSettingsNetWatch:
        values = patch.model_dump(exclude_unset=True, mode="json")
        if not values:
            raise ValueError("update requires at least one field")

        stmt = (
            update(guild_settings_netwatch_table)
            .where(guild_settings_netwatch_table.c.guild_id == guild_id)
            .values(**values)
            .returning(guild_settings_netwatch_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is None:
            raise GuildSettingsNetWatchNotFoundError(data={"guild_id": guild_id})
        return GuildSettingsNetWatch.model_validate(row)
