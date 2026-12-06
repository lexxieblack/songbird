"""Integration tests for the guild/user registry repositories."""

import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.guild_settings import UpdateGuildSettings
from songbird.db.models.registry.guild_settings_ai import UpdateGuildSettingsAI
from songbird.db.models.registry.guild_settings_logging import UpdateGuildSettingsLogging
from songbird.db.models.registry.guild_settings_roles import UpdateGuildSettingsRoles
from songbird.db.repositories.registry.bot_user import BotUserRepository
from songbird.db.repositories.registry.guild import GuildRepository
from songbird.db.repositories.registry.guild_settings import GuildSettingsRepository
from songbird.db.repositories.registry.guild_settings_ai import GuildSettingsAIRepository
from songbird.db.repositories.registry.guild_settings_logging import GuildSettingsLoggingRepository
from songbird.db.repositories.registry.guild_settings_roles import GuildSettingsRolesRepository

pytestmark = pytest.mark.db


async def test_mark_joined_is_idempotent(public_session: AsyncSession) -> None:
    repo = GuildRepository(public_session)
    first = await repo.mark_joined(1)
    await public_session.commit()

    await asyncio.sleep(0.01)
    second = await repo.mark_joined(1)
    await public_session.commit()

    assert second.updated_at == first.updated_at


async def test_mark_left_is_idempotent_and_rejoin_clears_it(public_session: AsyncSession) -> None:
    repo = GuildRepository(public_session)
    await repo.mark_joined(1)
    await public_session.commit()

    assert await repo.mark_left(1) is True
    await public_session.commit()
    assert await repo.mark_left(1) is False
    await public_session.commit()

    left = await repo.find(1)
    assert left is not None
    assert left.left_at is not None

    rejoined = await repo.mark_joined(1)
    await public_session.commit()

    assert rejoined.left_at is None
    assert [guild.guild_id for guild in await repo.list_left()] == []


async def test_ensure_does_not_touch_but_touch_does(public_session: AsyncSession) -> None:
    repo = BotUserRepository(public_session)
    first = await repo.ensure(1)
    await public_session.commit()

    await asyncio.sleep(0.01)
    ensured = await repo.ensure(1)
    await public_session.commit()
    assert ensured.last_seen_at == first.last_seen_at

    await asyncio.sleep(0.01)
    touched = await repo.touch(1)
    await public_session.commit()
    assert touched.last_seen_at > first.last_seen_at


async def test_guild_settings_defaults_and_triggered_update(public_session: AsyncSession) -> None:
    await GuildRepository(public_session).mark_joined(1)
    await public_session.commit()

    repo = GuildSettingsRepository(public_session)
    created = await repo.ensure(1)
    await public_session.commit()

    assert created.locale == "en"
    assert created.timezone == "UTC"

    await asyncio.sleep(0.01)
    updated = await repo.update(1, UpdateGuildSettings(locale="sv"))
    await public_session.commit()

    assert updated.locale == "sv"
    assert updated.updated_at > created.updated_at


async def test_guild_settings_update_requires_a_field(public_session: AsyncSession) -> None:
    await GuildRepository(public_session).mark_joined(1)
    await GuildSettingsRepository(public_session).ensure(1)
    await public_session.commit()

    with pytest.raises(ValueError, match="at least one field"):
        await GuildSettingsRepository(public_session).update(1, UpdateGuildSettings())


async def test_guild_settings_ai_defaults_and_update(public_session: AsyncSession) -> None:
    await GuildRepository(public_session).mark_joined(1)
    await public_session.commit()

    repo = GuildSettingsAIRepository(public_session)
    created = await repo.ensure(1)
    await public_session.commit()

    assert created.mention_enabled is True
    assert created.reply_enabled is True

    await asyncio.sleep(0.01)
    updated = await repo.update(1, UpdateGuildSettingsAI(reply_enabled=False))
    await public_session.commit()

    assert updated.reply_enabled is False
    assert updated.updated_at > created.updated_at


async def test_guild_settings_logging_defaults_and_update(public_session: AsyncSession) -> None:
    await GuildRepository(public_session).mark_joined(1)
    await public_session.commit()

    repo = GuildSettingsLoggingRepository(public_session)
    created = await repo.ensure(1)
    await public_session.commit()

    assert created.member_log_channel_id is None
    assert created.message_log_channel_id is None
    assert created.voice_log_channel_id is None
    assert created.message_log_ignored_channel_ids == []
    assert created.voice_log_ignored_channel_ids == []

    await asyncio.sleep(0.01)
    updated = await repo.update(1, UpdateGuildSettingsLogging(message_log_channel_id=99))
    await public_session.commit()

    assert updated.message_log_channel_id == 99
    assert updated.updated_at > created.updated_at


async def test_guild_settings_roles_defaults_and_update(public_session: AsyncSession) -> None:
    await GuildRepository(public_session).mark_joined(1)
    await public_session.commit()

    repo = GuildSettingsRolesRepository(public_session)
    created = await repo.ensure(1)
    await public_session.commit()

    assert created.auto_role_ids == []

    await asyncio.sleep(0.01)
    updated = await repo.update(1, UpdateGuildSettingsRoles(auto_role_ids=(7, 8)))
    await public_session.commit()

    assert updated.auto_role_ids == [7, 8]
    assert updated.updated_at > created.updated_at
