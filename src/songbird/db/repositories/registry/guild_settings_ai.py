from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.exceptions import GuildSettingsAINotFoundError
from songbird.db.models.registry.guild_settings_ai import (
    GuildSettingsAI,
    UpdateGuildSettingsAI,
    guild_settings_ai_table,
)


@dataclass
class GuildSettingsAIRepository:
    session: AsyncSession

    async def find(self, guild_id: int) -> GuildSettingsAI | None:
        stmt = select(guild_settings_ai_table).where(guild_settings_ai_table.c.guild_id == guild_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return GuildSettingsAI.model_validate(row) if row is not None else None

    async def ensure(self, guild_id: int) -> GuildSettingsAI:
        """Create the default row on first use; the guild row must already exist."""
        stmt = (
            pg_insert(guild_settings_ai_table)
            .values(guild_id=guild_id)
            .on_conflict_do_nothing(index_elements=[guild_settings_ai_table.c.guild_id])
            .returning(guild_settings_ai_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is not None:
            return GuildSettingsAI.model_validate(row)

        settings = await self.find(guild_id)
        if settings is None:
            raise GuildSettingsAINotFoundError(data={"guild_id": guild_id})
        return settings

    async def update(self, guild_id: int, patch: UpdateGuildSettingsAI) -> GuildSettingsAI:
        values = patch.model_dump(exclude_unset=True, mode="json")
        if not values:
            raise ValueError("update requires at least one field")

        stmt = (
            update(guild_settings_ai_table)
            .where(guild_settings_ai_table.c.guild_id == guild_id)
            .values(**values)
            .returning(guild_settings_ai_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is None:
            raise GuildSettingsAINotFoundError(data={"guild_id": guild_id})
        return GuildSettingsAI.model_validate(row)
