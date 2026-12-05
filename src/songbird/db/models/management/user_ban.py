from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Table, Text, func

from songbird.db.models.base import BaseDBModel, metadata

user_ban_table = Table(
    "user_ban",
    metadata,
    Column("user_id", BigInteger, primary_key=True, autoincrement=False),
    Column("reason", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)


class UserBan(BaseDBModel):
    user_id: int
    reason: str | None
    created_at: datetime
