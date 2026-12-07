from datetime import datetime

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    Table,
    func,
    text,
)

from songbird.db.models.base import BaseDBModel, metadata

guild_member_roles_table = Table(
    "guild_member_roles",
    metadata,
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="guild_member_roles_guild_id_fkey"),
        nullable=False,
        autoincrement=False,
    ),
    Column("user_id", BigInteger, nullable=False, autoincrement=False),
    Column("role_ids", ARRAY(BigInteger), nullable=False, server_default=text("'{}'::bigint[]")),
    Column("left_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("guild_id", "user_id", name="guild_member_roles_pkey"),
)

Index("guild_member_roles_left_at_idx", guild_member_roles_table.c.left_at)


class GuildMemberRoles(BaseDBModel):
    guild_id: int
    user_id: int
    role_ids: list[int]
    left_at: datetime
