from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.exceptions import GuildSettingsNotFoundError
from songbird.db.models.registry.guild_settings import GuildSettings, guild_settings_table

UPDATABLE_FIELDS = frozenset({"locale", "timezone", "log_channel_id"})


@dataclass
class GuildSettingsRepository:
    session: AsyncSession

    async def get(self, guild_id: int) -> GuildSettings | None:
        stmt = select(guild_settings_table).where(guild_settings_table.c.guild_id == guild_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return GuildSettings.model_validate(row) if row is not None else None

    async def ensure(self, guild_id: int) -> GuildSettings:
        """Create the default row on first use; the guild row must already exist."""
        stmt = (
            pg_insert(guild_settings_table)
            .values(guild_id=guild_id)
            .on_conflict_do_nothing(index_elements=[guild_settings_table.c.guild_id])
            .returning(guild_settings_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is not None:
            return GuildSettings.model_validate(row)

        settings = await self.get(guild_id)
        if settings is None:
            raise GuildSettingsNotFoundError(data={"guild_id": guild_id})
        return settings

    async def update(self, guild_id: int, **values: Any) -> GuildSettings:
        if not values:
            raise ValueError("update requires at least one field")

        unknown = set(values) - UPDATABLE_FIELDS
        if unknown:
            raise ValueError(f"unsupported fields: {', '.join(sorted(unknown))}")

        stmt = (
            update(guild_settings_table)
            .where(guild_settings_table.c.guild_id == guild_id)
            .values(**values)
            .returning(guild_settings_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is None:
            raise GuildSettingsNotFoundError(data={"guild_id": guild_id})
        return GuildSettings.model_validate(row)
