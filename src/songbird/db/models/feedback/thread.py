from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, PrimaryKeyConstraint, Table, UniqueConstraint, func

from songbird.db.models.base import BaseDBModel, metadata

feedback_thread_table = Table(
    "feedback_thread",
    metadata,
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="feedback_thread_user_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("thread_id", BigInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("user_id", name="feedback_thread_pkey"),
    UniqueConstraint("thread_id", name="feedback_thread_thread_id_key"),
)


class FeedbackThread(BaseDBModel):
    user_id: int
    thread_id: int
    created_at: datetime
