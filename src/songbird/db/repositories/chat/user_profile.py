from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.chat.user_profile import UserProfile, user_profile_table


@dataclass
class UserProfileRepository:
    session: AsyncSession

    async def find(self, user_id: int) -> UserProfile | None:
        stmt = select(user_profile_table).where(user_profile_table.c.user_id == user_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return UserProfile.model_validate(row) if row is not None else None

    async def upsert(self, user_id: int, memory: str | None) -> UserProfile:
        """Set the user's memory; the ``bot_user`` row must already exist."""
        stmt = (
            pg_insert(user_profile_table)
            .values(user_id=user_id, memory=memory)
            .on_conflict_do_update(index_elements=[user_profile_table.c.user_id], set_={"memory": memory})
            .returning(user_profile_table)
        )
        result = await self.session.execute(stmt)
        return UserProfile.model_validate(result.mappings().one())

    async def delete(self, user_id: int) -> bool:
        stmt = delete(user_profile_table).where(user_profile_table.c.user_id == user_id).returning(user_profile_table.c.user_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None
