from datetime import datetime
from enum import StrEnum
from typing import Self

from pydantic import model_validator
from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    PrimaryKeyConstraint,
    Table,
    Text,
    func,
    text,
)

from songbird.db.models.base import BaseDBModel, BaseRequestModel, metadata


class BlackwallPunishment(StrEnum):
    LOG = "log"
    WARN = "warn"
    KICK = "kick"
    BAN = "ban"


# updated_at is set by the blackwall_set_updated_at trigger in the migrations.
blackwall_table = Table(
    "blackwall",
    metadata,
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="blackwall_guild_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("channel_id", BigInteger, nullable=True),
    Column("log_channel_id", BigInteger, nullable=True),
    Column("whitelisted_roles", ARRAY(BigInteger), nullable=False, server_default=text("'{}'::bigint[]")),
    Column("punishment", Text, nullable=False, server_default="ban"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", name="blackwall_pkey"),
    CheckConstraint("punishment IN ('log', 'warn', 'kick', 'ban')", name="blackwall_punishment_check"),
)


class Blackwall(BaseDBModel):
    guild_id: int
    channel_id: int | None
    log_channel_id: int | None
    whitelisted_roles: list[int]
    punishment: BlackwallPunishment
    created_at: datetime
    updated_at: datetime


class CreateBlackwall(BaseRequestModel):
    """Frozen request model; ``whitelisted_roles`` is a tuple so it cannot be mutated in place."""

    guild_id: int
    channel_id: int | None = None
    log_channel_id: int | None = None
    whitelisted_roles: tuple[int, ...] = ()
    punishment: BlackwallPunishment = BlackwallPunishment.BAN


class UpdateBlackwall(BaseRequestModel):
    channel_id: int | None = None
    log_channel_id: int | None = None
    whitelisted_roles: tuple[int, ...] | None = None
    punishment: BlackwallPunishment | None = None

    @model_validator(mode="after")
    def _non_nullable_fields(self) -> Self:
        for field in ("whitelisted_roles", "punishment"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self
