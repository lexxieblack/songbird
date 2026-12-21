"""Offline tests for the public-schema models; no database required."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from songbird.db.models.base import metadata
from songbird.db.models.registry.bot_user import BotUser, bot_user_table
from songbird.db.models.registry.guild import Guild, guild_table
from songbird.db.models.registry.guild_member_roles import GuildMemberRoles, guild_member_roles_table
from songbird.db.models.registry.guild_settings import GuildSettings, UpdateGuildSettings, guild_settings_table
from songbird.db.models.registry.guild_settings_ai import (
    GuildSettingsAI,
    UpdateGuildSettingsAI,
    guild_settings_ai_table,
)
from songbird.db.models.registry.guild_settings_netwatch import (
    GuildSettingsNetWatch,
    UpdateGuildSettingsNetWatch,
    guild_settings_netwatch_table,
)
from songbird.db.models.registry.guild_settings_roles import (
    GuildSettingsRoles,
    UpdateGuildSettingsRoles,
    guild_settings_roles_table,
)

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
TABLES = (
    guild_table,
    guild_settings_table,
    guild_settings_ai_table,
    guild_settings_netwatch_table,
    guild_settings_roles_table,
    guild_member_roles_table,
    bot_user_table,
)
EXPECTED_TABLES = {
    "guild",
    "guild_settings",
    "guild_settings_ai",
    "guild_settings_netwatch",
    "guild_settings_roles",
    "guild_member_roles",
    "bot_user",
    "user_settings",
    "user_memory",
    "conversation",
    "message",
    "message_file",
    "feedback_thread",
    "user_ban",
    "guild_ban",
    "blackwall",
    "bot_settings",
    "audit_log",
    "game",
    "game_player",
    "game_message",
    "game_stats",
    "game_wallet",
    "game_ledger",
    "guild_games_settings",
    "user_games_settings",
    "daily_result",
    "daily_play",
}


def test_metadata_registers_every_table() -> None:
    import songbird.db.models  # noqa: F401 - importing the package registers all tables

    assert set(metadata.tables) == EXPECTED_TABLES


def test_registry_tables_use_the_public_schema() -> None:
    for table in TABLES:
        assert table.schema is None


def test_guild_table_shape() -> None:
    assert set(guild_table.columns.keys()) == {"guild_id", "joined_at", "left_at", "updated_at"}
    assert list(guild_table.primary_key.columns.keys()) == ["guild_id"]
    assert guild_table.c.left_at.nullable is True
    assert {index.name for index in guild_table.indexes} == {"guild_left_at_idx"}


def test_guild_settings_cascades_from_guild() -> None:
    assert set(guild_settings_table.columns.keys()) == {
        "guild_id",
        "locale",
        "timezone",
        "created_at",
        "updated_at",
    }
    assert list(guild_settings_table.primary_key.columns.keys()) == ["guild_id"]

    foreign_key = next(iter(guild_settings_table.c.guild_id.foreign_keys))
    assert foreign_key.target_fullname == "guild.guild_id"
    assert foreign_key.ondelete == "CASCADE"


def test_bot_user_table_shape() -> None:
    assert set(bot_user_table.columns.keys()) == {"user_id", "first_seen_at", "last_seen_at"}
    assert list(bot_user_table.primary_key.columns.keys()) == ["user_id"]
    assert {index.name for index in bot_user_table.indexes} == {"bot_user_last_seen_at_idx"}


def test_guild_settings_ai_shape() -> None:
    assert set(guild_settings_ai_table.columns.keys()) == {
        "guild_id",
        "mention_enabled",
        "reply_enabled",
        "created_at",
        "updated_at",
    }
    foreign_key = next(iter(guild_settings_ai_table.c.guild_id.foreign_keys))
    assert foreign_key.target_fullname == "guild.guild_id"
    assert foreign_key.ondelete == "CASCADE"


def test_guild_settings_netwatch_shape() -> None:
    assert set(guild_settings_netwatch_table.columns.keys()) == {
        "guild_id",
        "member_log_channel_id",
        "message_log_channel_id",
        "voice_log_channel_id",
        "message_log_ignored_channel_ids",
        "voice_log_ignored_channel_ids",
        "created_at",
        "updated_at",
    }
    foreign_key = next(iter(guild_settings_netwatch_table.c.guild_id.foreign_keys))
    assert foreign_key.target_fullname == "guild.guild_id"
    assert foreign_key.ondelete == "CASCADE"


def test_guild_settings_roles_shape() -> None:
    assert set(guild_settings_roles_table.columns.keys()) == {
        "guild_id",
        "auto_role_ids",
        "keep_roles_enabled",
        "created_at",
        "updated_at",
    }
    foreign_key = next(iter(guild_settings_roles_table.c.guild_id.foreign_keys))
    assert foreign_key.target_fullname == "guild.guild_id"
    assert foreign_key.ondelete == "CASCADE"


def test_guild_member_roles_shape() -> None:
    assert set(guild_member_roles_table.columns.keys()) == {
        "guild_id",
        "user_id",
        "role_ids",
        "left_at",
    }
    assert list(guild_member_roles_table.primary_key.columns.keys()) == ["guild_id", "user_id"]
    assert {index.name for index in guild_member_roles_table.indexes} == {"guild_member_roles_left_at_idx"}
    foreign_key = next(iter(guild_member_roles_table.c.guild_id.foreign_keys))
    assert foreign_key.target_fullname == "guild.guild_id"
    assert foreign_key.ondelete == "CASCADE"


def test_update_guild_settings_validates_fields() -> None:
    patch = UpdateGuildSettings(locale="sv")

    assert patch.model_dump(exclude_unset=True) == {"locale": "sv"}
    with pytest.raises(ValidationError):
        UpdateGuildSettings(created_at=NOW)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        UpdateGuildSettings(locale=None)
    with pytest.raises(ValidationError):
        UpdateGuildSettings(timezone=None)


def test_update_guild_settings_ai_validates_fields() -> None:
    patch = UpdateGuildSettingsAI(mention_enabled=False)

    assert patch.model_dump(exclude_unset=True) == {"mention_enabled": False}
    with pytest.raises(ValidationError):
        UpdateGuildSettingsAI()
    with pytest.raises(ValidationError):
        UpdateGuildSettingsAI(mention_enabled=None)


def test_update_guild_settings_netwatch_validates_fields() -> None:
    patch = UpdateGuildSettingsNetWatch(member_log_channel_id=None)

    assert patch.model_dump(exclude_unset=True) == {"member_log_channel_id": None}
    with pytest.raises(ValidationError):
        UpdateGuildSettingsNetWatch()
    with pytest.raises(ValidationError):
        UpdateGuildSettingsNetWatch(message_log_ignored_channel_ids=None)


def test_update_guild_settings_roles_validates_fields() -> None:
    patch = UpdateGuildSettingsRoles(auto_role_ids=(1, 2))

    assert patch.model_dump(exclude_unset=True) == {"auto_role_ids": (1, 2)}
    with pytest.raises(ValidationError):
        UpdateGuildSettingsRoles()
    with pytest.raises(ValidationError):
        UpdateGuildSettingsRoles(auto_role_ids=None)
    with pytest.raises(ValidationError):
        UpdateGuildSettingsRoles(keep_roles_enabled=None)


def test_registry_models_validate_rows() -> None:
    guild = Guild.model_validate({"guild_id": 1, "joined_at": NOW, "left_at": None, "updated_at": NOW})
    settings = GuildSettings.model_validate(
        {
            "guild_id": 1,
            "locale": "en",
            "timezone": "UTC",
            "created_at": NOW,
            "updated_at": NOW,
        }
    )
    ai = GuildSettingsAI.model_validate(
        {
            "guild_id": 1,
            "mention_enabled": True,
            "reply_enabled": False,
            "created_at": NOW,
            "updated_at": NOW,
        }
    )
    netwatch = GuildSettingsNetWatch.model_validate(
        {
            "guild_id": 1,
            "member_log_channel_id": None,
            "message_log_channel_id": 2,
            "voice_log_channel_id": None,
            "message_log_ignored_channel_ids": [5],
            "voice_log_ignored_channel_ids": [],
            "created_at": NOW,
            "updated_at": NOW,
        }
    )
    roles = GuildSettingsRoles.model_validate(
        {
            "guild_id": 1,
            "auto_role_ids": [3, 4],
            "keep_roles_enabled": True,
            "created_at": NOW,
            "updated_at": NOW,
        }
    )
    snapshot = GuildMemberRoles.model_validate(
        {
            "guild_id": 1,
            "user_id": 2,
            "role_ids": [3],
            "left_at": NOW,
        }
    )
    user = BotUser.model_validate({"user_id": 2, "first_seen_at": NOW, "last_seen_at": NOW})

    assert guild.left_at is None
    assert settings.locale == "en"
    assert ai.reply_enabled is False
    assert netwatch.message_log_channel_id == 2
    assert netwatch.message_log_ignored_channel_ids == [5]
    assert roles.auto_role_ids == [3, 4]
    assert roles.keep_roles_enabled is True
    assert snapshot.role_ids == [3]
    assert user.user_id == 2


def test_user_settings_defaults_and_update_validation() -> None:
    from songbird.db.models.registry.user_settings import UpdateUserSettings, user_settings_table
    from songbird.models.user_settings import UserSettings

    assert set(user_settings_table.columns.keys()) == {
        "user_id",
        "chat_ephemeral",
        "chat_search_enabled",
        "memory_enabled",
        "chat_hint_seen",
        "created_at",
        "updated_at",
    }
    assert UserSettings() == UserSettings(
        chat_ephemeral=True,
        chat_search_enabled=True,
        memory_enabled=True,
        chat_hint_seen=False,
    )

    with pytest.raises(ValidationError):
        UpdateUserSettings()
    with pytest.raises(ValidationError):
        UpdateUserSettings(chat_ephemeral=None)
