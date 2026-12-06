from datetime import datetime
from typing import Self

from pydantic import model_validator
from sqlalchemy import (
    ARRAY,
    BigInteger,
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
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="guild_settings_roles_pkey"),
)


class GuildSettingsRoles(BaseDBModel):
    guild_id: int
    auto_role_ids: list[int]
    created_at: datetime
    updated_at: datetime


class UpdateGuildSettingsRoles(BaseRequestModel):
    auto_role_ids: tuple[int, ...] | None = None

    @model_validator(mode="after")
    def _requires_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("update requires at least one field")
        if "auto_role_ids" in self.model_fields_set and self.auto_role_ids is None:
            raise ValueError("auto_role_ids cannot be null")
        return self
