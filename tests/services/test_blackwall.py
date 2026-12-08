"""Integration tests for the blackwall service."""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.management.audit_log import AuditLogAction, CreateAuditLog
from songbird.db.models.management.blackwall import BlackwallPunishment, UpdateBlackwall
from songbird.db.models.management.exceptions import BlackwallAlreadyExistsError
from songbird.db.repositories.registry.guild import GuildRepository
from songbird.db.session import Database
from songbird.services.blackwall import BlackwallService

pytestmark = pytest.mark.db


async def _seed(session: AsyncSession, guild_id: int = 1) -> None:
    await GuildRepository(session).mark_joined(guild_id)
    await session.commit()


async def test_create_defaults_and_caches(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = BlackwallService(db)

    created = await service.create(1, channel_id=2, log_channel_id=3, whitelisted_roles=[4])

    assert created.guild_id == 1
    assert created.channel_id == 2
    assert created.log_channel_id == 3
    assert created.whitelisted_roles == [4]
    assert created.punishment is BlackwallPunishment.BAN
    assert await service.find(1) is created


async def test_duplicate_create_raises(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = BlackwallService(db)
    await service.create(1)

    with pytest.raises(BlackwallAlreadyExistsError):
        await service.create(1)


async def test_update_and_missing_find(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = BlackwallService(db)
    await service.create(1)

    updated = await service.update(
        1,
        UpdateBlackwall(channel_id=20, whitelisted_roles=(7, 8), punishment=BlackwallPunishment.KICK),
    )

    assert updated.channel_id == 20
    assert updated.whitelisted_roles == [7, 8]
    assert updated.punishment is BlackwallPunishment.KICK
    assert await service.find(999) is None


async def test_count_punishments_includes_log_actions(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = BlackwallService(db)
    await service.create(1)

    await service.record_punishment(
        target_id=1,
        guild_id=1,
        channel_id=2,
        punishment=BlackwallPunishment.WARN,
    )
    await service.record_punishment(
        target_id=1,
        guild_id=1,
        channel_id=2,
        punishment=BlackwallPunishment.BAN,
    )
    async with db.session() as repos:
        await repos.audit.create(CreateAuditLog(action=AuditLogAction.BLACKWALL_LOG, guild_id=1, target_id=1))

    assert await service.count_punishments(1) == 3
    rows = (await public_session.execute(text("SELECT action FROM audit_log WHERE guild_id = 1"))).all()
    assert {row[0] for row in rows} == {
        AuditLogAction.BLACKWALL_WARN.value,
        AuditLogAction.BLACKWALL_BAN.value,
        AuditLogAction.BLACKWALL_LOG.value,
    }
