from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.exceptions import UserSettingsNotFoundError
from songbird.db.models.registry.user_settings import (
    UpdateUserSettings,
    UserSettingsRow,
    user_settings_table,
)


@dataclass
class UserSettingsRepository:
    session: AsyncSession

    async def find(self, user_id: int) -> UserSettingsRow | None:
        stmt = select(user_settings_table).where(user_settings_table.c.user_id == user_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return UserSettingsRow.model_validate(row) if row is not None else None

    async def ensure(self, user_id: int) -> UserSettingsRow:
        """Create the default row on first use; the bot_user row must already exist."""
        stmt = (
            pg_insert(user_settings_table)
            .values(user_id=user_id)
            .on_conflict_do_nothing(index_elements=[user_settings_table.c.user_id])
            .returning(user_settings_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is not None:
            return UserSettingsRow.model_validate(row)

        settings = await self.find(user_id)
        if settings is None:
            raise UserSettingsNotFoundError(data={"user_id": user_id})
        return settings

    async def update(self, user_id: int, patch: UpdateUserSettings) -> UserSettingsRow:
        values = patch.model_dump(exclude_unset=True, mode="json")
        if not values:
            raise ValueError("update requires at least one field")

        stmt = (
            update(user_settings_table)
            .where(user_settings_table.c.user_id == user_id)
            .values(**values)
            .returning(user_settings_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is None:
            raise UserSettingsNotFoundError(data={"user_id": user_id})
        return UserSettingsRow.model_validate(row)
