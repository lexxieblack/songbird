from datetime import datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import model_validator
from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, PrimaryKeyConstraint, Table, Text, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from songbird.db.models.base import BaseDBModel, metadata


class ConversationScope(StrEnum):
    USER = "user"
    GUILD = "guild"


conversation_table = Table(
    "conversation",
    metadata,
    Column("id", PGUUID(as_uuid=True), nullable=False),
    Column("scope", Text, nullable=False),
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="conversation_user_id_fkey"),
        nullable=True,
    ),
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="conversation_guild_id_fkey"),
        nullable=True,
    ),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("id", name="conversation_pkey"),
    CheckConstraint("scope IN ('user', 'guild')", name="conversation_scope_check"),
    CheckConstraint(
        "(scope = 'user' AND user_id IS NOT NULL AND guild_id IS NULL)"
        " OR (scope = 'guild' AND guild_id IS NOT NULL AND user_id IS NULL)",
        name="conversation_owner_check",
    ),
)

Index(
    "conversation_user_key_idx",
    conversation_table.c.user_id,
    unique=True,
    postgresql_where=conversation_table.c.scope == ConversationScope.USER.value,
)
Index(
    "conversation_guild_key_idx",
    conversation_table.c.guild_id,
    unique=True,
    postgresql_where=conversation_table.c.scope == ConversationScope.GUILD.value,
)


class Conversation(BaseDBModel):
    id: UUID
    scope: ConversationScope
    user_id: int | None
    guild_id: int | None
    created_at: datetime

    @model_validator(mode="after")
    def _exactly_one_owner(self) -> Self:
        is_user = self.scope is ConversationScope.USER
        if is_user and (self.user_id is None or self.guild_id is not None):
            raise ValueError("a user conversation requires user_id and no guild_id")
        if not is_user and (self.guild_id is None or self.user_id is not None):
            raise ValueError("a guild conversation requires guild_id and no user_id")
        return self
