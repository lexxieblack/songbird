from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import Field
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    Table,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata


class AuditLogAction(StrEnum):
    USER_BAN = "user_ban"
    USER_UNBAN = "user_unban"
    GUILD_BAN = "guild_ban"
    GUILD_UNBAN = "guild_unban"
    BLACKWALL_LOG = "blackwall_log"
    BLACKWALL_WARN = "blackwall_warn"
    BLACKWALL_KICK = "blackwall_kick"
    BLACKWALL_BAN = "blackwall_ban"


BLACKWALL_TRIGGER_ACTIONS = (
    AuditLogAction.BLACKWALL_LOG,
    AuditLogAction.BLACKWALL_WARN,
    AuditLogAction.BLACKWALL_KICK,
    AuditLogAction.BLACKWALL_BAN,
)

audit_log_table = Table(
    "audit_log",
    metadata,
    Column("id", PGUUID(as_uuid=True), nullable=False),
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="SET NULL", name="audit_log_guild_id_fkey"),
        nullable=True,
    ),
    Column("actor_id", BigInteger, nullable=True),
    Column("target_id", BigInteger, nullable=True),
    Column("channel_id", BigInteger, nullable=True),
    Column("action", Text, nullable=False),
    # Object-shaped metadata is the app contract; a JSONB object CHECK would be a future migration.
    Column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("id", name="audit_log_pkey"),
    CheckConstraint(
        "action IN ("
        "'user_ban', 'user_unban', 'guild_ban', 'guild_unban', "
        "'blackwall_log', 'blackwall_warn', 'blackwall_kick', 'blackwall_ban'"
        ")",
        name="audit_log_action_check",
    ),
)

Index(
    "audit_log_guild_action_idx",
    audit_log_table.c.guild_id,
    audit_log_table.c.action,
    audit_log_table.c.created_at.desc(),
)
Index("audit_log_target_idx", audit_log_table.c.target_id, audit_log_table.c.created_at.desc())


class AuditLog(BaseDBModel):
    id: UUID
    guild_id: int | None
    actor_id: int | None
    target_id: int | None
    channel_id: int | None
    action: AuditLogAction
    metadata: dict[str, Any]
    created_at: datetime


class CreateAuditLog(BaseRequestModel):
    """Frozen request model; ``metadata`` is typed as a read-only mapping by contract."""

    action: AuditLogAction
    guild_id: int | None = None
    actor_id: int | None = None
    target_id: int | None = None
    channel_id: int | None = None
    metadata: Mapping[str, Any] = Field(default_factory=dict)
