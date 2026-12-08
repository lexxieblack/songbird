"""Offline tests for moderation, blackwall, and audit models."""

from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import pytest
from pydantic import ValidationError

from songbird.db.models.management.audit_log import (
    BLACKWALL_TRIGGER_ACTIONS,
    AuditLog,
    AuditLogAction,
    CreateAuditLog,
    audit_log_table,
)
from songbird.db.models.management.blackwall import (
    Blackwall,
    BlackwallPunishment,
    CreateBlackwall,
    UpdateBlackwall,
    blackwall_table,
)
from songbird.db.models.management.bot_settings import (
    BotSettings,
    BotStatus,
    UpdateBotSettings,
    bot_settings_table,
)
from songbird.db.models.management.exceptions import (
    BlackwallAlreadyExistsError,
    BlackwallNotFoundError,
    BotSettingsNotFoundError,
    GuildBanAlreadyExistsError,
    UserBanAlreadyExistsError,
)
from songbird.db.models.management.guild_ban import GuildBan, guild_ban_table
from songbird.db.models.management.user_ban import UserBan, user_ban_table

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def test_management_tables_use_the_public_schema() -> None:
    for table in (user_ban_table, guild_ban_table, blackwall_table, bot_settings_table, audit_log_table):
        assert table.schema is None
        assert table.fullname == table.name


def test_bans_are_independent_of_registries() -> None:
    assert set(user_ban_table.columns.keys()) == {"user_id", "reason", "created_at"}
    assert set(guild_ban_table.columns.keys()) == {"guild_id", "reason", "created_at"}
    assert not user_ban_table.c.user_id.foreign_keys
    assert not guild_ban_table.c.guild_id.foreign_keys


def test_blackwall_table_shape() -> None:
    assert set(blackwall_table.columns.keys()) == {
        "guild_id",
        "channel_id",
        "log_channel_id",
        "whitelisted_roles",
        "punishment",
        "created_at",
        "updated_at",
    }
    assert "banned_count" not in blackwall_table.columns

    foreign_key = next(iter(blackwall_table.c.guild_id.foreign_keys))
    assert foreign_key.target_fullname == "guild.guild_id"
    assert foreign_key.ondelete == "CASCADE"

    check_names = {constraint.name for constraint in blackwall_table.constraints}
    assert "blackwall_punishment_check" in check_names

    roles_default = blackwall_table.c.whitelisted_roles.server_default
    assert roles_default is not None
    assert "{}" in str(cast(Any, roles_default).arg)


def test_bot_settings_table_shape() -> None:
    assert set(bot_settings_table.columns.keys()) == {
        "id",
        "status",
        "activity",
        "created_at",
        "updated_at",
    }

    check_names = {constraint.name for constraint in bot_settings_table.constraints}
    assert {
        "bot_settings_singleton_check",
        "bot_settings_status_check",
        "bot_settings_activity_check",
    } <= check_names

    id_default = bot_settings_table.c.id.server_default
    assert id_default is not None
    assert "1" in str(cast(Any, id_default).arg)
    assert bot_settings_table.c.activity.nullable is True


def test_update_bot_settings_trims_and_validates() -> None:
    patch = UpdateBotSettings(activity="  listening  ")
    assert patch.activity == "listening"
    assert patch.model_dump(exclude_unset=True, mode="json") == {"activity": "listening"}

    cleared = UpdateBotSettings(activity="   ")
    assert cleared.activity is None
    assert cleared.model_dump(exclude_unset=True, mode="json") == {"activity": None}

    assert UpdateBotSettings(activity=None).activity is None
    assert UpdateBotSettings(status=BotStatus.DND).status is BotStatus.DND

    with pytest.raises(ValidationError):
        UpdateBotSettings()
    with pytest.raises(ValidationError):
        UpdateBotSettings(status=None)
    with pytest.raises(ValidationError):
        UpdateBotSettings(activity="x" * 129)
    with pytest.raises(ValidationError):
        UpdateBotSettings(status="away")  # type: ignore[arg-type]


def test_bot_settings_reads_rows() -> None:
    settings = BotSettings.model_validate(
        {
            "id": 1,
            "status": "idle",
            "activity": None,
            "created_at": NOW,
            "updated_at": NOW,
        }
    )

    assert settings.status is BotStatus.IDLE
    assert settings.activity is None


def test_create_blackwall_defaults() -> None:
    first = CreateBlackwall(guild_id=1)

    assert first.channel_id is None
    assert first.punishment is BlackwallPunishment.BAN
    assert first.whitelisted_roles == ()
    assert not hasattr(first.whitelisted_roles, "append")

    with pytest.raises(ValidationError):
        first.punishment = BlackwallPunishment.KICK


def test_update_blackwall_validates_fields() -> None:
    patch = UpdateBlackwall(channel_id=None, punishment=BlackwallPunishment.KICK)

    assert patch.model_dump(exclude_unset=True) == {
        "channel_id": None,
        "punishment": BlackwallPunishment.KICK,
    }
    with pytest.raises(ValidationError):
        UpdateBlackwall(created_at=NOW)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        UpdateBlackwall(punishment=None)
    with pytest.raises(ValidationError):
        UpdateBlackwall(whitelisted_roles=None)


def test_blackwall_reads_rows() -> None:
    config = Blackwall.model_validate(
        {
            "guild_id": 1,
            "channel_id": None,
            "log_channel_id": 2,
            "whitelisted_roles": [3],
            "punishment": "kick",
            "created_at": NOW,
            "updated_at": NOW,
        }
    )

    assert config.punishment is BlackwallPunishment.KICK


def test_audit_log_actions_cover_the_check_constraint() -> None:
    assert {action.value for action in AuditLogAction} == {
        "user_ban",
        "user_unban",
        "guild_ban",
        "guild_unban",
        "blackwall_log",
        "blackwall_warn",
        "blackwall_kick",
        "blackwall_ban",
    }
    check = next(constraint for constraint in audit_log_table.constraints if constraint.name == "audit_log_action_check")
    check_sql = str(cast(Any, check).sqltext)
    assert all(action.value in check_sql for action in AuditLogAction)

    assert AuditLogAction.BLACKWALL_LOG in BLACKWALL_TRIGGER_ACTIONS
    assert set(BLACKWALL_TRIGGER_ACTIONS) == {
        AuditLogAction.BLACKWALL_LOG,
        AuditLogAction.BLACKWALL_WARN,
        AuditLogAction.BLACKWALL_KICK,
        AuditLogAction.BLACKWALL_BAN,
    }


def test_audit_log_guild_fk_is_set_null() -> None:
    foreign_key = next(iter(audit_log_table.c.guild_id.foreign_keys))

    assert foreign_key.target_fullname == "guild.guild_id"
    assert foreign_key.ondelete == "SET NULL"


def test_create_audit_log_defaults_every_optional_field() -> None:
    first = CreateAuditLog(action=AuditLogAction.USER_BAN)
    second = CreateAuditLog(action=AuditLogAction.USER_UNBAN)

    assert first.guild_id is None
    assert first.actor_id is None
    assert first.target_id is None
    assert first.channel_id is None
    assert first.metadata == {}
    assert first.metadata is not second.metadata

    with pytest.raises(ValidationError):
        first.action = AuditLogAction.GUILD_BAN


def test_audit_log_and_ban_rows_validate() -> None:
    log = AuditLog.model_validate(
        {
            "id": uuid4(),
            "guild_id": 1,
            "actor_id": 2,
            "target_id": 3,
            "channel_id": 4,
            "action": "blackwall_ban",
            "metadata": {"reason": "spam"},
            "created_at": NOW,
        }
    )
    user_ban = UserBan.model_validate({"user_id": 1, "reason": None, "created_at": NOW})
    guild_ban = GuildBan.model_validate({"guild_id": 1, "reason": "spam", "created_at": NOW})

    assert log.action is AuditLogAction.BLACKWALL_BAN
    assert log.metadata == {"reason": "spam"}
    assert user_ban.reason is None
    assert guild_ban.reason == "spam"


@pytest.mark.parametrize(
    ("error_type", "message"),
    [
        (UserBanAlreadyExistsError, "User ban already exists"),
        (GuildBanAlreadyExistsError, "Guild ban already exists"),
        (BlackwallAlreadyExistsError, "Blackwall config already exists for this guild"),
        (BlackwallNotFoundError, "Blackwall config not found for this guild"),
        (BotSettingsNotFoundError, "Bot settings not found"),
    ],
)
def test_management_exceptions_have_default_messages(error_type: type[Exception], message: str) -> None:
    assert str(error_type()) == message
