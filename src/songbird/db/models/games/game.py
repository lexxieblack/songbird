from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import Field
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    SmallInteger,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from songbird.db.models.base import BaseDBModel, metadata


class GameStatus(StrEnum):
    LOBBY = "lobby"
    ACTIVE = "active"
    FINISHED = "finished"
    ABANDONED = "abandoned"
    EXPIRED = "expired"


class Outcome(StrEnum):
    WIN = "win"
    LOSS = "loss"
    DRAW = "draw"
    FORFEIT = "forfeit"


game_table = Table(
    "game",
    metadata,
    Column("game_id", PGUUID(as_uuid=True), nullable=False),
    Column("kind", Text, nullable=False),
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="game_guild_id_fkey"),
        nullable=True,
    ),
    Column("channel_id", BigInteger, nullable=True),
    Column("message_id", BigInteger, nullable=True),
    Column(
        "host_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="SET NULL", name="game_host_id_fkey"),
        nullable=True,
    ),
    Column(
        "invitee_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="SET NULL", name="game_invitee_id_fkey"),
        nullable=True,
    ),
    Column("excluded_ids", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("capacity", SmallInteger, nullable=False, server_default="2"),
    Column("bet", BigInteger, nullable=False, server_default="0"),
    Column("status", Text, nullable=False, server_default="lobby"),
    Column("state", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("state_version", Integer, nullable=False, server_default="0"),
    Column("schema_version", Integer, nullable=False, server_default="1"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("game_id", name="game_pkey"),
    CheckConstraint("capacity >= 1", name="game_capacity_check"),
    CheckConstraint("bet >= 0", name="game_bet_check"),
    CheckConstraint("state_version >= 0", name="game_state_version_check"),
    CheckConstraint("schema_version >= 1", name="game_schema_version_check"),
    CheckConstraint(
        "status IN ('lobby', 'active', 'finished', 'abandoned', 'expired')",
        name="game_status_check",
    ),
)

Index("game_status_expires_idx", game_table.c.status, game_table.c.expires_at)
Index(
    "game_channel_status_idx",
    game_table.c.channel_id,
    game_table.c.status,
    postgresql_where=game_table.c.channel_id.is_not(None),
)
Index("game_guild_idx", game_table.c.guild_id)
Index("game_kind_updated_idx", game_table.c.kind, game_table.c.status, game_table.c.updated_at)


class Game(BaseDBModel):
    game_id: UUID
    kind: str
    guild_id: int | None
    channel_id: int | None
    message_id: int | None
    host_id: int | None
    invitee_id: int | None
    excluded_ids: list[int] = Field(default_factory=list)
    capacity: int
    bet: int
    status: GameStatus
    state: dict[str, Any]
    state_version: int
    schema_version: int
    created_at: datetime
    updated_at: datetime
    expires_at: datetime


game_player_table = Table(
    "game_player",
    metadata,
    Column(
        "game_id",
        PGUUID(as_uuid=True),
        ForeignKey("game.game_id", ondelete="CASCADE", name="game_player_game_id_fkey"),
        nullable=False,
    ),
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="game_player_user_id_fkey"),
        nullable=False,
    ),
    Column("seat", SmallInteger, nullable=False),
    Column("outcome", Text, nullable=True),
    Column("stake", BigInteger, nullable=False, server_default="0"),
    Column("rating_before", Integer, nullable=True),
    Column("rating_after", Integer, nullable=True),
    PrimaryKeyConstraint("game_id", "user_id", name="game_player_pkey"),
    UniqueConstraint("game_id", "seat", name="game_player_game_id_seat_key"),
    CheckConstraint("seat >= 0", name="game_player_seat_check"),
    CheckConstraint(
        "outcome IN ('win', 'loss', 'draw', 'forfeit')",
        name="game_player_outcome_check",
    ),
    CheckConstraint("stake >= 0", name="game_player_stake_check"),
)

Index("game_player_user_idx", game_player_table.c.user_id)


class GamePlayer(BaseDBModel):
    game_id: UUID
    user_id: int
    seat: int
    outcome: Outcome | None
    stake: int
    rating_before: int | None
    rating_after: int | None


game_message_table = Table(
    "game_message",
    metadata,
    Column(
        "game_id",
        PGUUID(as_uuid=True),
        ForeignKey("game.game_id", ondelete="CASCADE", name="game_message_game_id_fkey"),
        nullable=False,
    ),
    Column("seat", SmallInteger, nullable=False),
    Column("channel_id", BigInteger, nullable=False),
    Column("message_id", BigInteger, nullable=False),
    PrimaryKeyConstraint("game_id", "seat", name="game_message_pkey"),
    CheckConstraint("seat >= 0", name="game_message_seat_check"),
)


class GameMessage(BaseDBModel):
    game_id: UUID
    seat: int
    channel_id: int
    message_id: int


game_stats_table = Table(
    "game_stats",
    metadata,
    Column("stat_id", PGUUID(as_uuid=True), nullable=False),
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="game_stats_user_id_fkey"),
        nullable=False,
    ),
    Column("kind", Text, nullable=False),
    Column(
        "guild_id",
        BigInteger,
        ForeignKey("guild.guild_id", ondelete="CASCADE", name="game_stats_guild_id_fkey"),
        nullable=True,
    ),
    Column("wins", Integer, nullable=False, server_default="0"),
    Column("losses", Integer, nullable=False, server_default="0"),
    Column("draws", Integer, nullable=False, server_default="0"),
    Column("rating", Integer, nullable=False, server_default="1000"),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("stat_id", name="game_stats_pkey"),
    CheckConstraint("wins >= 0", name="game_stats_wins_check"),
    CheckConstraint("losses >= 0", name="game_stats_losses_check"),
    CheckConstraint("draws >= 0", name="game_stats_draws_check"),
    CheckConstraint("rating >= 0", name="game_stats_rating_check"),
)

Index(
    "game_stats_guild_key_idx",
    game_stats_table.c.user_id,
    game_stats_table.c.kind,
    game_stats_table.c.guild_id,
    unique=True,
    postgresql_where=game_stats_table.c.guild_id.is_not(None),
)
Index(
    "game_stats_global_key_idx",
    game_stats_table.c.user_id,
    game_stats_table.c.kind,
    unique=True,
    postgresql_where=game_stats_table.c.guild_id.is_(None),
)


class GameStats(BaseDBModel):
    stat_id: UUID
    user_id: int
    kind: str
    guild_id: int | None
    wins: int
    losses: int
    draws: int
    rating: int
    updated_at: datetime

    @property
    def games_played(self) -> int:
        return self.wins + self.losses + self.draws


class BoardLocation(BaseDBModel):
    """One place a board is rendered: the public channel or a seat's DM."""

    seat: int | None = None
    channel_id: int
    message_id: int


class GameSnapshot(BaseDBModel):
    game: Game
    players: list[GamePlayer] = Field(default_factory=list)
    messages: list[GameMessage] = Field(default_factory=list)

    @property
    def seats(self) -> dict[int, int]:
        return {player.seat: player.user_id for player in self.players}

    @property
    def stakes(self) -> dict[int, int]:
        return {player.seat: player.stake for player in self.players}

    @property
    def boards(self) -> list[BoardLocation]:
        boards: list[BoardLocation] = []
        if self.game.channel_id is not None and self.game.message_id is not None:
            boards.append(BoardLocation(channel_id=self.game.channel_id, message_id=self.game.message_id))
        boards.extend(
            BoardLocation(seat=message.seat, channel_id=message.channel_id, message_id=message.message_id)
            for message in self.messages
        )
        return boards
