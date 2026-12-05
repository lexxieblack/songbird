from datetime import datetime
from typing import Self

from pydantic import model_validator
from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, PrimaryKeyConstraint, Table, Text, func

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata

guild_settings_table = Table(
    "guild_settings",
    metadata,
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="guild_settings_guild_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("locale", Text, nullable=False, server_default="en"),
    Column("timezone", Text, nullable=False, server_default="UTC"),
    Column("log_channel_id", BigInteger, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="guild_settings_pkey"),
)


class GuildSettings(BaseDBModel):
    guild_id: int
    locale: str
    timezone: str
    log_channel_id: int | None
    created_at: datetime
    updated_at: datetime


class UpdateGuildSettings(BaseRequestModel):
    locale: str | None = None
    timezone: str | None = None
    log_channel_id: int | None = None

    @model_validator(mode="after")
    def _required_strings_cannot_be_null(self) -> Self:
        for field in ("locale", "timezone"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self
