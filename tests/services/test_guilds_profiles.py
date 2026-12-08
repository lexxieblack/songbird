"""Integration tests for guild registry, user settings, and memory services."""

import pytest

from songbird.db.models.chat.exceptions import MemoryDuplicateError, MemoryLimitError
from songbird.db.models.chat.user_memory import MemorySource
from songbird.db.models.registry.user_settings import UpdateUserSettings
from songbird.db.session import Database
from songbird.services.guilds import GuildService
from songbird.services.memory import MEMORY_LIMIT, MEMORY_MAX_CHARS, MemoryService
from songbird.services.user_settings import UserSettingsService

pytestmark = pytest.mark.db


async def test_guild_sync_marks_joins_and_leaves(db: Database) -> None:
    service = GuildService(db)
    await service.joined(1)
    await service.joined(2)

    await service.sync({1, 3})

    async with db.session() as repos:
        assert await repos.guilds.find(1) is not None
        assert await repos.guilds.find(3) is not None
        left = await repos.guilds.find(2)
        assert left is not None
        assert left.left_at is not None


async def test_guild_join_and_leave(db: Database) -> None:
    service = GuildService(db)
    joined = await service.joined(1)

    assert joined.left_at is None
    assert await service.left(1) is True
    assert await service.left(1) is False


async def test_user_settings_defaults_and_update(db: Database) -> None:
    service = UserSettingsService(db)

    defaults = await service.get(1)
    assert defaults.chat_ephemeral is True
    assert defaults.chat_search_enabled is True
    assert defaults.memory_enabled is True
    assert defaults.chat_hint_seen is False

    ensured = await service.ensure(1)
    assert ensured == defaults

    updated = await service.update(1, UpdateUserSettings(chat_ephemeral=False, memory_enabled=False))
    assert updated.chat_ephemeral is False
    assert updated.memory_enabled is False
    assert updated.chat_search_enabled is True
    assert await service.get(1) == updated


async def test_memory_create_list_update_delete(db: Database) -> None:
    service = MemoryService(db)

    first = await service.create(1, "likes tea", source=MemorySource.USER)
    second = await service.create(1, "works nights")
    assert await service.count(1) == 2
    assert [memory.id for memory in await service.list(1)] == [second.id, first.id]

    updated = await service.update(first.id, 1, "likes coffee")
    assert updated.content == "likes coffee"

    assert await service.delete(first.id, 1) is True
    assert await service.delete(first.id, 1) is False
    assert await service.count(1) == 1
    assert await service.delete_all(1) == 1
    assert await service.count(1) == 0


async def test_memory_rejects_duplicates_and_respects_the_cap(db: Database) -> None:
    service = MemoryService(db)
    await service.create(1, "likes tea")

    with pytest.raises(MemoryDuplicateError):
        await service.create(1, "LIKES TEA")

    for index in range(1, MEMORY_LIMIT):
        await service.create(1, f"fact {index}")

    with pytest.raises(MemoryLimitError):
        await service.create(1, "one too many")


@pytest.mark.parametrize("content", ["", "   ", "x" * (MEMORY_MAX_CHARS + 1)])
async def test_memory_create_rejects_invalid_content(db: Database, content: str) -> None:
    with pytest.raises(ValueError, match=f"1-{MEMORY_MAX_CHARS}"):
        await MemoryService(db).create(1, content)


async def test_memory_prompt_block_contains_ids_and_count(db: Database) -> None:
    service = MemoryService(db)
    memory = await service.create(1, "likes tea")

    block, count = await service.prompt_block(1)

    assert count == 1
    assert f"[{memory.id}] likes tea" in block
    assert f"1 of {MEMORY_LIMIT}" in block
