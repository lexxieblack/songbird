from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.exceptions import GuildSettingsLoggingNotFoundError
from songbird.db.models.registry.guild_settings_logging import (
    GuildSettingsLogging,
    UpdateGuildSettingsLogging,
    guild_settings_logging_table,
)


@dataclass
class GuildSettingsLoggingRepository:
    session: AsyncSession

    async def find(self, guild_id: int) -> GuildSettingsLogging | None:
        stmt = select(guild_settings_logging_table).where(guild_settings_logging_table.c.guild_id == guild_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return GuildSettingsLogging.model_validate(row) if row is not None else None

    async def ensure(self, guild_id: int) -> GuildSettingsLogging:
        """Create the default row on first use; the guild row must already exist."""
        stmt = (
            pg_insert(guild_settings_logging_table)
            .values(guild_id=guild_id)
            .on_conflict_do_nothing(index_elements=[guild_settings_logging_table.c.guild_id])
            .returning(guild_settings_logging_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is not None:
            return GuildSettingsLogging.model_validate(row)

        settings = await self.find(guild_id)
        if settings is None:
            raise GuildSettingsLoggingNotFoundError(data={"guild_id": guild_id})
        return settings

    async def update(self, guild_id: int, patch: UpdateGuildSettingsLogging) -> GuildSettingsLogging:
        values = patch.model_dump(exclude_unset=True, mode="json")
        if not values:
            raise ValueError("update requires at least one field")

        stmt = (
            update(guild_settings_logging_table)
            .where(guild_settings_logging_table.c.guild_id == guild_id)
            .values(**values)
            .returning(guild_settings_logging_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is None:
            raise GuildSettingsLoggingNotFoundError(data={"guild_id": guild_id})
        return GuildSettingsLogging.model_validate(row)
