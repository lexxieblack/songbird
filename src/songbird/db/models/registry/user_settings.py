from datetime import datetime
from typing import Self

from pydantic import model_validator
from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, PrimaryKeyConstraint, Table, func, text

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata

# updated_at is set by the user_settings_set_updated_at trigger in the migrations.
user_settings_table = Table(
    "user_settings",
    metadata,
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="user_settings_user_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("chat_ephemeral", Boolean, nullable=False, server_default=text("TRUE")),
    Column("chat_search_enabled", Boolean, nullable=False, server_default=text("TRUE")),
    Column("memory_enabled", Boolean, nullable=False, server_default=text("TRUE")),
    Column("chat_hint_seen", Boolean, nullable=False, server_default=text("FALSE")),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("user_id", name="user_settings_pkey"),
)


class UserSettingsRow(BaseDBModel):
    user_id: int
    chat_ephemeral: bool
    chat_search_enabled: bool
    memory_enabled: bool
    chat_hint_seen: bool
    created_at: datetime
    updated_at: datetime


class UpdateUserSettings(BaseRequestModel):
    chat_ephemeral: bool | None = None
    chat_search_enabled: bool | None = None
    memory_enabled: bool | None = None
    chat_hint_seen: bool | None = None

    @model_validator(mode="after")
    def _requires_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("update requires at least one field")
        for field in ("chat_ephemeral", "chat_search_enabled", "memory_enabled", "chat_hint_seen"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self
