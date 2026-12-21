from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Index, PrimaryKeyConstraint, Table, func

from songbird.db.models.base import BaseDBModel, metadata

bot_user_table = Table(
    "bot_user",
    metadata,
    Column("user_id", BigInteger, nullable=False, autoincrement=False),
    Column("first_seen_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("last_seen_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("user_id", name="bot_user_pkey"),
)

Index("bot_user_last_seen_at_idx", bot_user_table.c.last_seen_at)


class BotUser(BaseDBModel):
    user_id: int
    first_seen_at: datetime
    last_seen_at: datetime
