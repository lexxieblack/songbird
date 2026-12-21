from datetime import datetime
from typing import Self

from pydantic import model_validator
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    PrimaryKeyConstraint,
    Table,
    func,
    text,
)

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata

# updated_at is set by the guild_settings_ai_set_updated_at trigger in the migrations.
guild_settings_ai_table = Table(
    "guild_settings_ai",
    metadata,
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="guild_settings_ai_guild_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("mention_enabled", Boolean, nullable=False, server_default=text("TRUE")),
    Column("reply_enabled", Boolean, nullable=False, server_default=text("TRUE")),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="guild_settings_ai_pkey"),
)


class GuildSettingsAI(BaseDBModel):
    guild_id: int
    mention_enabled: bool
    reply_enabled: bool
    created_at: datetime
    updated_at: datetime


class UpdateGuildSettingsAI(BaseRequestModel):
    mention_enabled: bool | None = None
    reply_enabled: bool | None = None

    @model_validator(mode="after")
    def _requires_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("update requires at least one field")
        for field in ("mention_enabled", "reply_enabled"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self
