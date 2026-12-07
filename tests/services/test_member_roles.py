"""Role snapshot service: retention, consumption, and erasure."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.repositories.registry.guild import GuildRepository
from songbird.db.repositories.registry.guild_member_roles import GuildMemberRolesRepository
from songbird.db.session import Database
from songbird.services.member_roles import MemberRolesService

pytestmark = pytest.mark.db


async def _seed(session: AsyncSession, guild_id: int = 1) -> None:
    await GuildRepository(session).mark_joined(guild_id)
    await session.commit()


async def test_record_and_take(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = MemberRolesService(db)

    await service.record(1, 7, (2, 3))

    assert await service.take(1, 7) == [2, 3]
    assert await service.take(1, 7) is None


async def test_expired_snapshot_is_not_restored(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = MemberRolesService(db)
    await service.record(1, 7, (2,))

    await public_session.execute(
        text("UPDATE guild_member_roles SET left_at = :left_at WHERE guild_id = 1 AND user_id = 7"),
        {"left_at": datetime.now(UTC) - timedelta(days=31)},
    )
    await public_session.commit()

    assert await service.take(1, 7) is None
    assert await GuildMemberRolesRepository(public_session).count_for_guild(1) == 0


async def test_count_and_forget_guild(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    await _seed(public_session, guild_id=2)
    service = MemberRolesService(db)
    await service.record(1, 7, (2,))
    await service.record(1, 8, (3,))
    await service.record(2, 7, (4,))

    assert await service.count_for_guild(1) == 2
    assert await service.forget_guild(1) == 2
    assert await service.count_for_guild(1) == 0
    assert await service.count_for_guild(2) == 1


async def test_forget_user_spans_guilds(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    await _seed(public_session, guild_id=2)
    service = MemberRolesService(db)
    await service.record(1, 7, (2,))
    await service.record(2, 7, (3,))
    await service.record(1, 8, (4,))

    assert await service.forget_user(7) == 2
    assert await GuildMemberRolesRepository(public_session).count_for_guild(1) == 1


async def test_purge_expired_only_removes_old_rows(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = MemberRolesService(db)
    await service.record(1, 7, (2,))
    await service.record(1, 8, (3,))

    await public_session.execute(
        text("UPDATE guild_member_roles SET left_at = :left_at WHERE guild_id = 1 AND user_id = 7"),
        {"left_at": datetime.now(UTC) - timedelta(days=31)},
    )
    await public_session.commit()

    assert await service.purge_expired() == 1
    assert await GuildMemberRolesRepository(public_session).count_for_guild(1) == 1
