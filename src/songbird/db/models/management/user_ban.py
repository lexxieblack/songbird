from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, PrimaryKeyConstraint, Table, Text, func

from songbird.db.models.base import BaseDBModel, metadata

user_ban_table = Table(
    "user_ban",
    metadata,
    Column("user_id", BigInteger, nullable=False, autoincrement=False),
    Column("reason", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("user_id", name="user_ban_pkey"),
)


class UserBan(BaseDBModel):
    user_id: int
    reason: str | None
    created_at: datetime
