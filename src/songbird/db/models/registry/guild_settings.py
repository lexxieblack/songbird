from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Table, Text, func

from songbird.db.models.base import BaseDBModel, metadata

# updated_at is set by the guild_settings_set_updated_at trigger in the migrations.
guild_settings_table = Table(
    "guild_settings",
    metadata,
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="guild_settings_guild_id_fkey"),
        primary_key=True,
        autoincrement=False,
    ),
    Column("locale", Text, nullable=False, server_default="en"),
    Column("timezone", Text, nullable=False, server_default="UTC"),
    Column("log_channel_id", BigInteger, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)


class GuildSettings(BaseDBModel):
    guild_id: int
    locale: str
    timezone: str
    log_channel_id: int | None
    created_at: datetime
    updated_at: datetime
