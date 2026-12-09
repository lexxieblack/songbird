from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.games.wallet import (
    GameWallet,
    LedgerEntry,
    LedgerReason,
    game_ledger_table,
    game_wallet_table,
)
from songbird.utils.id_factory import make_id


@dataclass
class WalletRepository:
    session: AsyncSession

    async def find(self, user_id: int) -> GameWallet | None:
        stmt = select(game_wallet_table).where(game_wallet_table.c.user_id == user_id)
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return GameWallet.model_validate(row) if row is not None else None

    async def insert_default(self, user_id: int, starting_balance: int) -> GameWallet | None:
        """Create a wallet on first touch; ``None`` when another writer got there first."""
        stmt = (
            pg_insert(game_wallet_table)
            .values(user_id=user_id, balance=starting_balance)
            .on_conflict_do_nothing(index_elements=[game_wallet_table.c.user_id])
            .returning(game_wallet_table)
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return GameWallet.model_validate(row) if row is not None else None

    async def add_balance(
        self,
        user_id: int,
        delta: int,
        *,
        lifetime_delta: int = 0,
    ) -> GameWallet | None:
        """Apply a signed delta atomically; ``None`` means the wallet is missing."""
        stmt = (
            update(game_wallet_table)
            .where(game_wallet_table.c.user_id == user_id)
            .values(
                balance=game_wallet_table.c.balance + delta,
                lifetime_earned=game_wallet_table.c.lifetime_earned + lifetime_delta,
            )
            .returning(game_wallet_table)
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return GameWallet.model_validate(row) if row is not None else None

    async def deduct_if_covered(self, user_id: int, amount: int) -> GameWallet | None:
        """Deduct only when the balance covers it; ``None`` means insufficient or missing."""
        stmt = (
            update(game_wallet_table)
            .where(
                game_wallet_table.c.user_id == user_id,
                game_wallet_table.c.balance >= amount,
            )
            .values(balance=game_wallet_table.c.balance - amount)
            .returning(game_wallet_table)
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return GameWallet.model_validate(row) if row is not None else None

    async def claim_once(self, user_id: int, today: date, amount: int) -> GameWallet | None:
        """Add the claim only when no claim exists for ``today`` (or later)."""
        stmt = (
            update(game_wallet_table)
            .where(
                game_wallet_table.c.user_id == user_id,
                (game_wallet_table.c.last_claim_on.is_(None)) | (game_wallet_table.c.last_claim_on < today),
            )
            .values(
                balance=game_wallet_table.c.balance + amount,
                last_claim_on=today,
            )
            .returning(game_wallet_table)
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return GameWallet.model_validate(row) if row is not None else None

    async def add_ledger(
        self,
        user_id: int,
        delta: int,
        reason: LedgerReason,
        balance_after: int,
        *,
        game_id: UUID | None = None,
    ) -> LedgerEntry:
        stmt = (
            pg_insert(game_ledger_table)
            .values(
                entry_id=make_id(),
                user_id=user_id,
                delta=delta,
                reason=reason.value,
                game_id=game_id,
                balance_after=balance_after,
            )
            .returning(game_ledger_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return LedgerEntry.model_validate(row)

    async def history(self, user_id: int, limit: int = 10) -> list[LedgerEntry]:
        stmt = (
            select(game_ledger_table)
            .where(game_ledger_table.c.user_id == user_id)
            .order_by(game_ledger_table.c.created_at.desc(), game_ledger_table.c.entry_id.desc())
            .limit(limit)
        )
        rows = (await self.session.execute(stmt)).mappings()
        return [LedgerEntry.model_validate(row) for row in rows]

    async def prune_before(self, cutoff: datetime) -> int:
        stmt = delete(game_ledger_table).where(game_ledger_table.c.created_at < cutoff)
        result = await self.session.execute(stmt)
        return int(result.rowcount)  # type: ignore[attr-defined]
