"""Integration tests for the user-memory repository."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.chat.exceptions import MemoryDuplicateError, MemoryNotFoundError
from songbird.db.models.chat.user_memory import CreateUserMemory, UpdateUserMemory
from songbird.db.repositories.chat.user_memory import UserMemoryRepository
from songbird.db.repositories.registry.bot_user import BotUserRepository

pytestmark = pytest.mark.db


async def _setup(session: AsyncSession, user_id: int = 1) -> None:
    await BotUserRepository(session).ensure(user_id)
    await session.commit()


async def test_find_is_scoped_to_the_owner(public_session: AsyncSession) -> None:
    await _setup(public_session)
    repo = UserMemoryRepository(public_session)
    memory = await repo.create(CreateUserMemory(user_id=1, content="likes tea"))
    await public_session.commit()

    found = await repo.find(memory.id, 1)
    assert found is not None
    assert found.content == "likes tea"
    assert await repo.find(memory.id, 2) is None


async def test_update_duplicate_content_raises_duplicate_error(public_session: AsyncSession) -> None:
    await _setup(public_session)
    repo = UserMemoryRepository(public_session)
    await repo.create(CreateUserMemory(user_id=1, content="likes tea"))
    second = await repo.create(CreateUserMemory(user_id=1, content="works nights"))
    await public_session.commit()

    with pytest.raises(MemoryDuplicateError):
        await repo.update(second.id, 1, UpdateUserMemory(content="LIKES TEA"))
    await public_session.rollback()

    unchanged = await repo.find(second.id, 1)
    assert unchanged is not None
    assert unchanged.content == "works nights"


async def test_update_is_scoped_to_the_owner(public_session: AsyncSession) -> None:
    await _setup(public_session)
    repo = UserMemoryRepository(public_session)
    memory = await repo.create(CreateUserMemory(user_id=1, content="likes tea"))
    await public_session.commit()

    with pytest.raises(MemoryNotFoundError):
        await repo.update(memory.id, 2, UpdateUserMemory(content="likes coffee"))
