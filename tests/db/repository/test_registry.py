"""Integration tests for the guild/user registry repositories."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.registry.exceptions import (
    GuildSettingsAINotFoundError,
    GuildSettingsNetWatchNotFoundError,
    GuildSettingsRolesNotFoundError,
    UserSettingsNotFoundError,
)
from songbird.db.models.registry.guild_settings_ai import UpdateGuildSettingsAI
from songbird.db.models.registry.guild_settings_netwatch import UpdateGuildSettingsNetWatch
from songbird.db.models.registry.guild_settings_roles import UpdateGuildSettingsRoles
from songbird.db.models.registry.user_settings import UpdateUserSettings
from songbird.db.repositories.registry.bot_user import BotUserRepository
from songbird.db.repositories.registry.guild import GuildRepository
from songbird.db.repositories.registry.guild_member_roles import GuildMemberRolesRepository
from songbird.db.repositories.registry.guild_settings_ai import GuildSettingsAIRepository
from songbird.db.repositories.registry.guild_settings_netwatch import GuildSettingsNetWatchRepository
from songbird.db.repositories.registry.guild_settings_roles import GuildSettingsRolesRepository
from songbird.db.repositories.registry.user_settings import UserSettingsRepository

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


@pytest.mark.parametrize(
    "repository_type",
    [GuildSettingsAIRepository, GuildSettingsNetWatchRepository, GuildSettingsRolesRepository],
)
async def test_settings_ensure_returns_the_existing_row(public_session: AsyncSession, repository_type: Any) -> None:
    await GuildRepository(public_session).mark_joined(1)
    await public_session.commit()

    first = await repository_type(public_session).ensure(1)
    await public_session.commit()

    again = await repository_type(public_session).ensure(1)
    await public_session.commit()

    assert again == first


@pytest.mark.parametrize(
    ("repository_type", "patch", "error_type"),
    [
        (GuildSettingsAIRepository, UpdateGuildSettingsAI(reply_enabled=False), GuildSettingsAINotFoundError),
        (
            GuildSettingsNetWatchRepository,
            UpdateGuildSettingsNetWatch(message_log_channel_id=99),
            GuildSettingsNetWatchNotFoundError,
        ),
        (GuildSettingsRolesRepository, UpdateGuildSettingsRoles(keep_roles_enabled=True), GuildSettingsRolesNotFoundError),
    ],
)
async def test_settings_update_missing_row_raises_not_found(
    public_session: AsyncSession, repository_type: Any, patch: Any, error_type: type[Exception]
) -> None:
    with pytest.raises(error_type):
        await repository_type(public_session).update(404, patch)


async def test_user_settings_update_missing_row_raises_not_found(public_session: AsyncSession) -> None:
    with pytest.raises(UserSettingsNotFoundError):
        await UserSettingsRepository(public_session).update(404, UpdateUserSettings(chat_ephemeral=False))


@pytest.mark.parametrize(
    ("repository_type", "defaults", "patch", "updated"),
    [
        (
            GuildSettingsAIRepository,
            {"mention_enabled": True, "reply_enabled": True},
            UpdateGuildSettingsAI(reply_enabled=False),
            {"reply_enabled": False},
        ),
        (
            GuildSettingsNetWatchRepository,
            {
                "member_log_channel_id": None,
                "message_log_channel_id": None,
                "voice_log_channel_id": None,
                "message_log_ignored_channel_ids": [],
                "voice_log_ignored_channel_ids": [],
            },
            UpdateGuildSettingsNetWatch(message_log_channel_id=99),
            {"message_log_channel_id": 99},
        ),
        (
            GuildSettingsRolesRepository,
            {"auto_role_ids": [], "keep_roles_enabled": False},
            UpdateGuildSettingsRoles(auto_role_ids=(7, 8)),
            {"auto_role_ids": [7, 8]},
        ),
        (
            GuildSettingsRolesRepository,
            {"auto_role_ids": [], "keep_roles_enabled": False},
            UpdateGuildSettingsRoles(keep_roles_enabled=True),
            {"keep_roles_enabled": True},
        ),
    ],
)
async def test_guild_settings_defaults_and_update(
    public_session: AsyncSession,
    repository_type: Any,
    defaults: dict[str, Any],
    patch: Any,
    updated: dict[str, Any],
) -> None:
    await GuildRepository(public_session).mark_joined(1)
    await public_session.commit()

    repo = repository_type(public_session)
    created = await repo.ensure(1)
    await public_session.commit()

    for field, value in defaults.items():
        assert getattr(created, field) == value

    await asyncio.sleep(0.01)
    result = await repo.update(1, patch)
    await public_session.commit()

    for field, value in updated.items():
        assert getattr(result, field) == value
    assert result.updated_at > created.updated_at


async def test_guild_member_roles_record_take_and_cleanup(public_session: AsyncSession) -> None:
    await GuildRepository(public_session).mark_joined(1)
    await GuildRepository(public_session).mark_joined(2)
    await public_session.commit()

    repo = GuildMemberRolesRepository(public_session)
    await repo.record(1, 7, (2, 3))
    await public_session.commit()

    assert await repo.count_for_guild(1) == 1
    snapshot = await repo.take(1, 7)
    await public_session.commit()

    assert snapshot is not None
    assert snapshot.role_ids == [2, 3]
    assert await repo.take(1, 7) is None

    await repo.record(1, 7, (2,))
    await repo.record(1, 8, (3,))
    await repo.record(2, 7, (4,))
    await public_session.commit()

    assert await repo.count_for_guild(1) == 2
    assert await repo.delete_for_guild(1) == 2
    assert await repo.count_for_guild(1) == 0
    assert await repo.delete_for_user(7) == 1
    assert await repo.delete_for_user(7) == 0


async def test_guild_member_roles_delete_before(public_session: AsyncSession) -> None:
    await GuildRepository(public_session).mark_joined(1)
    await public_session.commit()

    repo = GuildMemberRolesRepository(public_session)
    await repo.record(1, 7, (2,))
    await repo.record(1, 8, (3,))
    await public_session.commit()

    cutoff = datetime.now(UTC) - timedelta(days=30)

    assert await repo.delete_before(cutoff) == 0
    assert await repo.delete_before(datetime.now(UTC) + timedelta(days=1)) == 2
