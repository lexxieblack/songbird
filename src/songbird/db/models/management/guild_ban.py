from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, PrimaryKeyConstraint, Table, Text, func

from songbird.db.models.base import BaseDBModel, metadata

guild_ban_table = Table(
    "guild_ban",
    metadata,
    Column("guild_id", BigInteger, nullable=False, autoincrement=False),
    Column("reason", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="guild_ban_pkey"),
)


class GuildBan(BaseDBModel):
    guild_id: int
    reason: str | None
    created_at: datetime
