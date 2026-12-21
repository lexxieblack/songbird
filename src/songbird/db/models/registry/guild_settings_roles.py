from datetime import datetime
from typing import Self

from pydantic import model_validator
from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    PrimaryKeyConstraint,
    Table,
    func,
    text,
)

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata

# updated_at is set by the guild_settings_roles_set_updated_at trigger in the migrations.
guild_settings_roles_table = Table(
    "guild_settings_roles",
    metadata,
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="guild_settings_roles_guild_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("auto_role_ids", ARRAY(BigInteger), nullable=False, server_default=text("'{}'::bigint[]")),
    Column("keep_roles_enabled", Boolean, nullable=False, server_default=text("FALSE")),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="guild_settings_roles_pkey"),
)


class GuildSettingsRoles(BaseDBModel):
    guild_id: int
    auto_role_ids: list[int]
    keep_roles_enabled: bool
    created_at: datetime
    updated_at: datetime


class UpdateGuildSettingsRoles(BaseRequestModel):
    auto_role_ids: tuple[int, ...] | None = None
    keep_roles_enabled: bool | None = None

    @model_validator(mode="after")
    def _requires_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("update requires at least one field")
        for field in ("auto_role_ids", "keep_roles_enabled"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self
