from datetime import datetime
from typing import Self

from pydantic import model_validator
from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, PrimaryKeyConstraint, Table, func

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata

# updated_at is set by the guild_settings_logging_set_updated_at trigger in the migrations.
guild_settings_logging_table = Table(
    "guild_settings_logging",
    metadata,
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="guild_settings_logging_guild_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("member_log_channel_id", BigInteger, nullable=True),
    Column("message_log_channel_id", BigInteger, nullable=True),
    Column("voice_log_channel_id", BigInteger, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="guild_settings_logging_pkey"),
)


class GuildSettingsLogging(BaseDBModel):
    guild_id: int
    member_log_channel_id: int | None
    message_log_channel_id: int | None
    voice_log_channel_id: int | None
    created_at: datetime
    updated_at: datetime


class UpdateGuildSettingsLogging(BaseRequestModel):
    member_log_channel_id: int | None = None
    message_log_channel_id: int | None = None
    voice_log_channel_id: int | None = None

    @model_validator(mode="after")
    def _requires_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("update requires at least one field")
        return self
