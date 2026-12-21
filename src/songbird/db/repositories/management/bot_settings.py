from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.management.bot_settings import BotSettings, UpdateBotSettings, bot_settings_table
from songbird.db.models.management.exceptions import BotSettingsNotFoundError


@dataclass
class BotSettingsRepository:
    session: AsyncSession

    async def find(self) -> BotSettings | None:
        stmt = select(bot_settings_table).where(bot_settings_table.c.id == 1)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return BotSettings.model_validate(row) if row is not None else None

    async def ensure(self, status: str, activity: str | None) -> BotSettings:
        """Create the singleton row with the configured defaults; return the existing row otherwise."""
        stmt = (
            pg_insert(bot_settings_table)
            .values(id=1, status=status, activity=activity)
            .on_conflict_do_nothing(index_elements=[bot_settings_table.c.id])
            .returning(bot_settings_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is not None:
            return BotSettings.model_validate(row)

        settings = await self.find()
        if settings is None:
            raise BotSettingsNotFoundError()
        return settings

    async def update(self, patch: UpdateBotSettings) -> BotSettings:
        values = patch.model_dump(exclude_unset=True, mode="json")
        if not values:
            raise ValueError("update requires at least one field")

        stmt = (
            pg_insert(bot_settings_table)
            .values(id=1, **values)
            .on_conflict_do_update(
                index_elements=[bot_settings_table.c.id],
                set_=values,
            )
            .returning(bot_settings_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one()
        return BotSettings.model_validate(row)
