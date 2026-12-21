"""Composed server settings service, cache, and channel cleanup."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.guild_settings_ai import UpdateGuildSettingsAI
from songbird.db.models.registry.guild_settings_netwatch import UpdateGuildSettingsNetWatch
from songbird.db.models.registry.guild_settings_roles import UpdateGuildSettingsRoles
from songbird.db.repositories.registry.guild import GuildRepository
from songbird.db.repositories.registry.guild_settings_ai import GuildSettingsAIRepository
from songbird.db.session import Database
from songbird.services.server_settings import ServerSettingsService

pytestmark = pytest.mark.db


async def _seed(session: AsyncSession, guild_id: int = 1) -> None:
    await GuildRepository(session).mark_joined(guild_id)
    await session.commit()


async def test_missing_rows_return_defaults(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = ServerSettingsService(db)

    settings = await service.get(1)

    assert settings.ai.mention_enabled is True
    assert settings.ai.reply_enabled is True
    assert settings.netwatch.member_log_channel_id is None
    assert settings.netwatch.message_log_ignored_channel_ids == []
    assert settings.roles.auto_role_ids == []
    assert settings.roles.keep_roles_enabled is False


async def test_ensure_creates_defaults(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = ServerSettingsService(db)

    settings = await service.ensure(1)

    assert settings.ai.mention_enabled is True
    assert settings.ai.reply_enabled is True
    assert settings.netwatch.member_log_channel_id is None
    assert settings.roles.auto_role_ids == []
    assert await service.get(1) == settings


async def test_update_ai_and_netwatch(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = ServerSettingsService(db)
    await service.ensure(1)

    ai = await service.update_ai(1, UpdateGuildSettingsAI(reply_enabled=False))
    netwatch = await service.update_netwatch(1, UpdateGuildSettingsNetWatch(message_log_channel_id=20))

    assert ai.ai.reply_enabled is False
    assert netwatch.netwatch.message_log_channel_id == 20
    assert (await service.get(1)).netwatch.message_log_channel_id == 20


async def test_clear_log_channel_clears_every_matching_column(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = ServerSettingsService(db)
    await service.ensure(1)
    await service.update_netwatch(
        1,
        UpdateGuildSettingsNetWatch(
            member_log_channel_id=99,
            message_log_channel_id=99,
            voice_log_channel_id=99,
            message_log_ignored_channel_ids=(99, 5),
            voice_log_ignored_channel_ids=(99,),
        ),
    )

    cleared = await service.clear_log_channel(1, 99)

    assert cleared is not None
    assert cleared.netwatch.member_log_channel_id is None
    assert cleared.netwatch.message_log_channel_id is None
    assert cleared.netwatch.voice_log_channel_id is None
    assert cleared.netwatch.message_log_ignored_channel_ids == [5]
    assert cleared.netwatch.voice_log_ignored_channel_ids == []


async def test_update_roles_and_clear_deleted_role(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = ServerSettingsService(db)
    await service.ensure(1)

    updated = await service.update_roles(1, UpdateGuildSettingsRoles(auto_role_ids=(7, 8)))

    assert updated.roles.auto_role_ids == [7, 8]
    assert (await service.get(1)).roles.auto_role_ids == [7, 8]

    enabled = await service.update_roles(1, UpdateGuildSettingsRoles(keep_roles_enabled=True))

    assert enabled.roles.keep_roles_enabled is True

    cleared = await service.clear_role(1, 7)

    assert cleared is not None
    assert cleared.roles.auto_role_ids == [8]
    assert await service.clear_role(1, 7) is None


async def test_clear_log_channel_without_a_netwatch_row_is_none(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = ServerSettingsService(db)

    assert await service.clear_log_channel(1, 99) is None


async def test_clear_unrelated_channel_is_a_noop(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    service = ServerSettingsService(db)
    await service.ensure(1)

    assert await service.clear_log_channel(1, 99) is None


async def test_cache_is_invalidated_on_write_and_manual_invalidate(
    db: Database,
    public_session: AsyncSession,
) -> None:
    await _seed(public_session)
    service = ServerSettingsService(db)
    await service.ensure(1)
    assert (await service.get(1)).ai.mention_enabled is True

    await GuildSettingsAIRepository(public_session).update(1, UpdateGuildSettingsAI(mention_enabled=False))
    await public_session.commit()

    assert (await service.get(1)).ai.mention_enabled is True

    service.invalidate(1)
    assert (await service.get(1)).ai.mention_enabled is False
