from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from songbird.db.models.base import BaseDBModel, metadata


class LedgerReason(StrEnum):
    STARTING_GRANT = "starting_grant"
    CLAIM = "claim"
    BET_ESCROW = "bet_escrow"
    BET_REFUND = "bet_refund"
    GAME_PAYOUT = "game_payout"
    GAME_SETTLEMENT = "game_settlement"
    DAILY_STREAK = "daily_streak"


_LEDGER_REASONS = ", ".join(f"'{reason.value}'" for reason in LedgerReason)


game_wallet_table = Table(
    "game_wallet",
    metadata,
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="game_wallet_user_id_fkey"),
        nullable=False,
    ),
    Column("balance", BigInteger, nullable=False, server_default="0"),
    Column("lifetime_earned", BigInteger, nullable=False, server_default="0"),
    Column("last_claim_on", Date, nullable=True),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("user_id", name="game_wallet_pkey"),
    CheckConstraint("balance >= 0", name="game_wallet_balance_check"),
    CheckConstraint("lifetime_earned >= 0", name="game_wallet_lifetime_earned_check"),
)


class GameWallet(BaseDBModel):
    user_id: int
    balance: int
    lifetime_earned: int
    last_claim_on: date | None
    updated_at: datetime


game_ledger_table = Table(
    "game_ledger",
    metadata,
    Column("entry_id", PGUUID(as_uuid=True), nullable=False),
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="game_ledger_user_id_fkey"),
        nullable=False,
    ),
    Column("delta", BigInteger, nullable=False),
    Column("reason", Text, nullable=False),
    Column(
        "game_id",
        PGUUID(as_uuid=True),
        ForeignKey("game.game_id", ondelete="SET NULL", name="game_ledger_game_id_fkey"),
        nullable=True,
    ),
    Column("balance_after", BigInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("entry_id", name="game_ledger_pkey"),
    CheckConstraint("balance_after >= 0", name="game_ledger_balance_after_check"),
    CheckConstraint(f"reason IN ({_LEDGER_REASONS})", name="game_ledger_reason_check"),
)

Index("game_ledger_user_idx", game_ledger_table.c.user_id, game_ledger_table.c.created_at.desc())
Index("game_ledger_created_idx", game_ledger_table.c.created_at)


class LedgerEntry(BaseDBModel):
    entry_id: UUID
    user_id: int
    delta: int
    reason: str
    game_id: UUID | None
    balance_after: int
    created_at: datetime
