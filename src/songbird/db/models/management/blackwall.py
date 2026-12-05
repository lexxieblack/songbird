from datetime import datetime
from enum import StrEnum

from pydantic import ConfigDict
from sqlalchemy import ARRAY, BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Table, Text, func, text

from songbird.db.models.base import BaseDBModel, metadata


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
        primary_key=True,
        autoincrement=False,
    ),
    Column("channel_id", BigInteger, nullable=True),
    Column("log_channel_id", BigInteger, nullable=True),
    Column("whitelisted_roles", ARRAY(BigInteger), nullable=False, server_default=text("'{}'::bigint[]")),
    Column("punishment", Text, nullable=False, server_default="ban"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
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


class CreateBlackwall(BaseDBModel):
    """Frozen request model; ``whitelisted_roles`` is a tuple so it cannot be mutated in place."""

    model_config = ConfigDict(frozen=True)

    guild_id: int
    channel_id: int | None = None
    log_channel_id: int | None = None
    whitelisted_roles: tuple[int, ...] = ()
    punishment: BlackwallPunishment = BlackwallPunishment.BAN
