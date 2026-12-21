from datetime import datetime
from uuid import UUID

from pydantic import Field
from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, PrimaryKeyConstraint, Table, Text, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata

message_file_table = Table(
    "message_file",
    metadata,
    Column("id", PGUUID(as_uuid=True), nullable=False),
    Column(
        "message_id",
        PGUUID(as_uuid=True),
        ForeignKey("message.id", ondelete="CASCADE", name="message_file_message_id_fkey"),
        nullable=False,
    ),
    Column("filename", Text, nullable=False),
    Column("content", Text, nullable=False),
    Column("size_bytes", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("id", name="message_file_pkey"),
    CheckConstraint("filename <> ''", name="message_file_filename_check"),
    CheckConstraint("content <> ''", name="message_file_content_check"),
    CheckConstraint("size_bytes > 0", name="message_file_size_check"),
)

Index("message_file_message_name_idx", message_file_table.c.message_id, message_file_table.c.filename, unique=True)
Index("message_file_message_idx", message_file_table.c.message_id)


class MessageFile(BaseDBModel):
    id: UUID
    message_id: UUID
    filename: str
    content: str
    size_bytes: int
    created_at: datetime


class CreateMessageFile(BaseRequestModel):
    """A file to attach to a message that is about to be inserted."""

    message_id: UUID
    filename: str = Field(min_length=1)
    content: str = Field(min_length=1)
