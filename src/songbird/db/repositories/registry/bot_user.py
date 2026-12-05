from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.bot_user import BotUser, bot_user_table


@dataclass
class BotUserRepository:
    session: AsyncSession

    async def ensure(self, user_id: int) -> BotUser:
        """Insert the user on first sight without touching ``last_seen_at``."""
        stmt = (
            pg_insert(bot_user_table)
            .values(user_id=user_id)
            .on_conflict_do_nothing(index_elements=[bot_user_table.c.user_id])
            .returning(bot_user_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is not None:
            return BotUser.model_validate(row)

        user = await self.find(user_id)
        if user is None:
            raise RuntimeError(f"bot_user {user_id} disappeared during upsert")
        return user

    async def touch(self, user_id: int) -> BotUser:
        """Insert on first sight, or bump ``last_seen_at`` for an existing user."""
        stmt = (
            pg_insert(bot_user_table)
            .values(user_id=user_id)
            .on_conflict_do_update(index_elements=[bot_user_table.c.user_id], set_={"last_seen_at": func.now()})
            .returning(bot_user_table)
        )
        result = await self.session.execute(stmt)
        return BotUser.model_validate(result.mappings().one())

    async def find(self, user_id: int) -> BotUser | None:
        stmt = select(bot_user_table).where(bot_user_table.c.user_id == user_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return BotUser.model_validate(row) if row is not None else None

    async def delete(self, user_id: int) -> bool:
        """Erase the user and, through cascades, their profile, DM, and authored messages."""
        stmt = delete(bot_user_table).where(bot_user_table.c.user_id == user_id).returning(bot_user_table.c.user_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def list_stale(self, seen_before: datetime) -> list[BotUser]:
        stmt = select(bot_user_table).where(bot_user_table.c.last_seen_at < seen_before).order_by(bot_user_table.c.last_seen_at)
        result = await self.session.execute(stmt)
        return [BotUser.model_validate(row) for row in result.mappings()]
