from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, PrimaryKeyConstraint, Table, Text, func

from songbird.db.models.base import BaseDBModel, metadata

# updated_at is set by the user_profile_set_updated_at trigger in the migrations.
user_profile_table = Table(
    "user_profile",
    metadata,
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="user_profile_user_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("memory", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("user_id", name="user_profile_pkey"),
)


class UserProfile(BaseDBModel):
    user_id: int
    memory: str | None
    created_at: datetime
    updated_at: datetime
