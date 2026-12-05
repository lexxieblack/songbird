from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Index, PrimaryKeyConstraint, Table, func

from songbird.db.models.base import BaseDBModel, metadata

# updated_at is set by the guild_set_updated_at trigger in the migrations.
guild_table = Table(
    "guild",
    metadata,
    Column("guild_id", BigInteger, nullable=False, autoincrement=False),
    Column("joined_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("left_at", DateTime(timezone=True), nullable=True),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="guild_pkey"),
)

Index("guild_left_at_idx", guild_table.c.left_at)


class Guild(BaseDBModel):
    guild_id: int
    joined_at: datetime
    left_at: datetime | None
    updated_at: datetime
