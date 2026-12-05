from datetime import datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, PrimaryKeyConstraint, Table, Text, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata


class MessageRole(StrEnum):
    USER = "user"
    MODEL = "model"


message_table = Table(
    "message",
    metadata,
    Column("id", PGUUID(as_uuid=True), nullable=False),
    Column(
        "conversation_id",
        PGUUID(as_uuid=True),
        ForeignKey("conversation.id", ondelete="CASCADE", name="message_conversation_id_fkey"),
        nullable=False,
    ),
    Column(
        "author_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="message_author_id_fkey"),
        nullable=True,
    ),
    Column("role", Text, nullable=False),
    Column("content", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("id", name="message_pkey"),
    CheckConstraint("role IN ('user', 'model')", name="message_role_check"),
    CheckConstraint("content <> ''", name="message_content_check"),
    CheckConstraint("role <> 'model' OR author_id IS NULL", name="message_author_check"),
)

Index("message_conversation_idx", message_table.c.conversation_id, message_table.c.id)
Index(
    "message_author_idx",
    message_table.c.author_id,
    postgresql_where=message_table.c.author_id.is_not(None),
)


class Message(BaseDBModel):
    id: UUID
    conversation_id: UUID
    author_id: int | None
    role: MessageRole
    content: str
    created_at: datetime


class CreateMessage(BaseRequestModel):
    """A new message. User rows require ``author_id``; legacy NULL-author rows are read-only."""

    conversation_id: UUID
    role: MessageRole
    content: str = Field(min_length=1)
    author_id: int | None = None

    @model_validator(mode="after")
    def _author_matches_role(self) -> Self:
        if self.role is MessageRole.MODEL and self.author_id is not None:
            raise ValueError("a model message cannot carry an author_id")
        if self.role is MessageRole.USER and self.author_id is None:
            raise ValueError("a user message requires an author_id")
        return self
