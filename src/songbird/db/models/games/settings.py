from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Column, Date, DateTime, ForeignKey, PrimaryKeyConstraint, Table, func

from songbird.db.models.base import BaseDBModel, metadata

guild_games_settings_table = Table(
    "guild_games_settings",
    metadata,
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="guild_games_settings_guild_id_fkey"),
        nullable=False,
    ),
    Column("enabled", Boolean, nullable=False, server_default="true"),
    Column("daily_channel_id", BigInteger, nullable=True),
    Column("last_posted_on", Date, nullable=True),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="guild_games_settings_pkey"),
)


class GuildGamesSettings(BaseDBModel):
    guild_id: int
    enabled: bool
    daily_channel_id: int | None
    last_posted_on: date | None
    updated_at: datetime


user_games_settings_table = Table(
    "user_games_settings",
    metadata,
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="user_games_settings_user_id_fkey"),
        nullable=False,
    ),
    Column("nudges", Boolean, nullable=False, server_default="false"),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("user_id", name="user_games_settings_pkey"),
)


class UserGamesSettings(BaseDBModel):
    user_id: int
    nudges: bool
    updated_at: datetime
