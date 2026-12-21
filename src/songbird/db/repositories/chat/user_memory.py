from dataclasses import dataclass

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.chat.exceptions import MemoryDuplicateError, MemoryNotFoundError
from songbird.db.models.chat.user_memory import (
    CreateUserMemory,
    UpdateUserMemory,
    UserMemory,
    user_memory_table,
)


@dataclass
class UserMemoryRepository:
    session: AsyncSession

    async def create(self, memory: CreateUserMemory) -> UserMemory:
        """Insert one memory; the ``bot_user`` row must already exist."""
        stmt = (
            insert(user_memory_table)
            .values(user_id=memory.user_id, content=memory.content, source=memory.source.value)
            .returning(user_memory_table)
        )
        try:
            result = await self.session.execute(stmt)
        except IntegrityError as e:
            if _is_unique_violation(e):
                raise MemoryDuplicateError() from e
            raise
        return UserMemory.model_validate(result.mappings().one())

    async def find(self, memory_id: int, user_id: int) -> UserMemory | None:
        stmt = select(user_memory_table).where(
            user_memory_table.c.id == memory_id,
            user_memory_table.c.user_id == user_id,
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return UserMemory.model_validate(row) if row is not None else None

    async def list_for_user(self, user_id: int) -> list[UserMemory]:
        """Newest first, which is the prompt and panel order."""
        stmt = select(user_memory_table).where(user_memory_table.c.user_id == user_id).order_by(user_memory_table.c.id.desc())
        result = await self.session.execute(stmt)
        return [UserMemory.model_validate(row) for row in result.mappings()]

    async def count(self, user_id: int) -> int:
        stmt = select(func.count()).select_from(user_memory_table).where(user_memory_table.c.user_id == user_id)
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def update(self, memory_id: int, user_id: int, patch: UpdateUserMemory) -> UserMemory:
        stmt = (
            update(user_memory_table)
            .where(user_memory_table.c.id == memory_id, user_memory_table.c.user_id == user_id)
            .values(content=patch.content)
            .returning(user_memory_table)
        )
        try:
            result = await self.session.execute(stmt)
        except IntegrityError as e:
            if _is_unique_violation(e):
                raise MemoryDuplicateError() from e
            raise
        row = result.mappings().one_or_none()
        if row is None:
            raise MemoryNotFoundError()
        return UserMemory.model_validate(row)

    async def delete(self, memory_id: int, user_id: int) -> bool:
        stmt = (
            delete(user_memory_table)
            .where(user_memory_table.c.id == memory_id, user_memory_table.c.user_id == user_id)
            .returning(user_memory_table.c.id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def delete_all(self, user_id: int) -> int:
        stmt = delete(user_memory_table).where(user_memory_table.c.user_id == user_id)
        result = await self.session.execute(stmt)
        return int(result.rowcount)  # type: ignore[attr-defined]


def _is_unique_violation(error: IntegrityError) -> bool:
    return getattr(error.orig, "sqlstate", None) == "23505"
