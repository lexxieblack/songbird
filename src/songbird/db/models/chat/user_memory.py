from datetime import datetime
from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    PrimaryKeyConstraint,
    Table,
    Text,
    func,
)

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata


class MemorySource(StrEnum):
    MODEL = "model"
    USER = "user"


user_memory_table = Table(
    "user_memory",
    metadata,
    Column("id", BigInteger, Identity(always=True), nullable=False),
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="user_memory_user_id_fkey"),
        nullable=False,
    ),
    Column("content", Text, nullable=False),
    Column("source", Text, nullable=False, server_default="model"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("id", name="user_memory_pkey"),
    CheckConstraint("char_length(content) BETWEEN 1 AND 300", name="user_memory_content_check"),
    CheckConstraint("source IN ('model', 'user')", name="user_memory_source_check"),
)

Index(
    "user_memory_content_key_idx",
    user_memory_table.c.user_id,
    func.lower(user_memory_table.c.content),
    unique=True,
)
Index("user_memory_user_idx", user_memory_table.c.user_id, user_memory_table.c.id.desc())


class UserMemory(BaseDBModel):
    id: int
    user_id: int
    content: str
    source: MemorySource
    created_at: datetime
    updated_at: datetime


class CreateUserMemory(BaseRequestModel):
    user_id: int
    content: str = Field(min_length=1, max_length=300)
    source: MemorySource = MemorySource.MODEL

    @model_validator(mode="after")
    def _content_is_not_blank(self) -> Self:
        if not self.content.strip():
            raise ValueError("content cannot be blank")
        return self


class UpdateUserMemory(BaseRequestModel):
    content: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def _content_is_not_blank(self) -> Self:
        if not self.content.strip():
            raise ValueError("content cannot be blank")
        return self
