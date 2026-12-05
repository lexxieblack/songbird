from datetime import datetime
from enum import StrEnum
from typing import Self

from pydantic import Field, field_validator, model_validator
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    PrimaryKeyConstraint,
    SmallInteger,
    Table,
    Text,
    func,
    text,
)

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata


class BotStatus(StrEnum):
    ONLINE = "online"
    IDLE = "idle"
    DND = "dnd"
    INVISIBLE = "invisible"


# shortcut: custom status only; other activity types need an activity_type column
# and a stream URL for streaming, so they are a later additive migration.
# updated_at is set by the bot_settings_set_updated_at trigger in the migration.
bot_settings_table = Table(
    "bot_settings",
    metadata,
    Column("id", SmallInteger, nullable=False, server_default=text("1")),
    Column("status", Text, nullable=False, server_default="online"),
    Column("activity", Text, nullable=True, server_default="Hello World"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("id", name="bot_settings_pkey"),
    CheckConstraint("id = 1", name="bot_settings_singleton_check"),
    CheckConstraint("status IN ('online', 'idle', 'dnd', 'invisible')", name="bot_settings_status_check"),
    CheckConstraint(
        "activity IS NULL OR char_length(activity) BETWEEN 1 AND 128",
        name="bot_settings_activity_check",
    ),
)


class BotSettings(BaseDBModel):
    id: int
    status: BotStatus
    activity: str | None
    created_at: datetime
    updated_at: datetime


class UpdateBotSettings(BaseRequestModel):
    status: BotStatus | None = None
    activity: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("activity", mode="before")
    @classmethod
    def _strip_activity(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return value.strip() or None

    @model_validator(mode="after")
    def _requires_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("update requires at least one field")
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status cannot be null")
        return self
