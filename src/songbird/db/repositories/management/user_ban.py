from dataclasses import dataclass

from sqlalchemy import delete, exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.management.exceptions import UserBanAlreadyExistsError, UserBanNotFoundError
from songbird.db.models.management.user_ban import UserBan, user_ban_table


@dataclass
class UserBanRepository:
    session: AsyncSession

    async def create_ban(self, user_id: int, reason: str | None = None) -> UserBan:
        stmt = (
            pg_insert(user_ban_table)
            .values(user_id=user_id, reason=reason)
            .on_conflict_do_nothing(index_elements=[user_ban_table.c.user_id])
            .returning(user_ban_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is None:
            raise UserBanAlreadyExistsError(data={"user_id": user_id})
        return UserBan.model_validate(row)

    async def is_banned(self, user_id: int) -> bool:
        stmt = select(exists().where(user_ban_table.c.user_id == user_id))
        result = await self.session.execute(stmt)
        return bool(result.scalar_one())

    async def delete_ban(self, user_id: int) -> None:
        stmt = delete(user_ban_table).where(user_ban_table.c.user_id == user_id).returning(user_ban_table.c.user_id)
        result = await self.session.execute(stmt)
        if result.scalar_one_or_none() is None:
            raise UserBanNotFoundError(data={"user_id": user_id})

    async def list_bans(self) -> list[UserBan]:
        stmt = select(user_ban_table).order_by(user_ban_table.c.created_at.desc(), user_ban_table.c.user_id.desc())
        result = await self.session.execute(stmt)
        return [UserBan.model_validate(row) for row in result.mappings()]
