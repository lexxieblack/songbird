from datetime import datetime
from typing import Self

from pydantic import model_validator
from sqlalchemy import (
    ARRAY,
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    PrimaryKeyConstraint,
    Table,
    func,
    text,
)

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata

# updated_at is set by the guild_settings_netwatch_set_updated_at trigger in the migrations.
guild_settings_netwatch_table = Table(
    "guild_settings_netwatch",
    metadata,
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="guild_settings_netwatch_guild_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("member_log_channel_id", BigInteger, nullable=True),
    Column("message_log_channel_id", BigInteger, nullable=True),
    Column("voice_log_channel_id", BigInteger, nullable=True),
    Column(
        "message_log_ignored_channel_ids",
        ARRAY(BigInteger),
        nullable=False,
        server_default=text("'{}'::bigint[]"),
    ),
    Column(
        "voice_log_ignored_channel_ids",
        ARRAY(BigInteger),
        nullable=False,
        server_default=text("'{}'::bigint[]"),
    ),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="guild_settings_netwatch_pkey"),
)


class GuildSettingsNetWatch(BaseDBModel):
    guild_id: int
    member_log_channel_id: int | None
    message_log_channel_id: int | None
    voice_log_channel_id: int | None
    message_log_ignored_channel_ids: list[int]
    voice_log_ignored_channel_ids: list[int]
    created_at: datetime
    updated_at: datetime


class UpdateGuildSettingsNetWatch(BaseRequestModel):
    member_log_channel_id: int | None = None
    message_log_channel_id: int | None = None
    voice_log_channel_id: int | None = None
    message_log_ignored_channel_ids: tuple[int, ...] | None = None
    voice_log_ignored_channel_ids: tuple[int, ...] | None = None

    @model_validator(mode="after")
    def _requires_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("update requires at least one field")
        for field in ("message_log_ignored_channel_ids", "voice_log_ignored_channel_ids"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self
