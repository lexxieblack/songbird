"""Integration tests for guild registry and profile services."""

import pytest

from songbird.db.session import Database
from songbird.services.guilds import GuildService
from songbird.services.profiles import ProfileService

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


async def test_profile_save_creates_the_user_and_upserts(db: Database) -> None:
    service = ProfileService(db)

    assert await service.find(1) is None
    saved = await service.save(1, "likes tea")

    assert saved.memory == "likes tea"
    async with db.session() as repos:
        assert await repos.users.find(1) is not None

    updated = await service.save(1, "likes coffee")
    assert updated.memory == "likes coffee"
    assert await service.find(1) == updated
