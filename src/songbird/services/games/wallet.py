"""The one wallet. Every mutation writes a ledger row in the same transaction."""

from datetime import date, datetime
from uuid import UUID

from structlog import BoundLogger

from songbird.config import GamesSettings
from songbird.db.models.games.wallet import GameWallet, LedgerEntry, LedgerReason
from songbird.db.session import Database, Repositories
from songbird.games.base import InsufficientFunds
from songbird.utils.logging import get_logger


class WalletService:
    def __init__(self, db: Database, settings: GamesSettings, logger: BoundLogger | None = None) -> None:
        self.db = db
        self.settings = settings
        self.logger = logger or get_logger(__name__)

    async def get(self, user_id: int) -> GameWallet:
        async with self.db.session() as repos:
            return await self.get_within(repos, user_id)

    async def get_within(self, repos: Repositories, user_id: int) -> GameWallet:
        """Join the caller's transaction. Creates the wallet and its starting grant once."""
        await repos.users.ensure(user_id)
        wallet = await repos.wallets.find(user_id)
        if wallet is not None:
            return wallet

        created = await repos.wallets.insert_default(user_id, self.settings.starting_balance)
        if created is None:
            found = await repos.wallets.find(user_id)
            if found is None:
                raise RuntimeError(f"wallet {user_id} disappeared during upsert")
            return found

        if self.settings.starting_balance:
            await repos.wallets.add_ledger(
                user_id,
                self.settings.starting_balance,
                LedgerReason.STARTING_GRANT,
                created.balance,
            )
        return created

    async def claim(self, user_id: int, today: date) -> GameWallet | None:
        """Claim once per UTC date; ``None`` means it was already claimed."""
        async with self.db.session() as repos:
            await self.get_within(repos, user_id)
            updated = await repos.wallets.claim_once(user_id, today, self.settings.claim_amount)
            if updated is None:
                return None
            await repos.wallets.add_ledger(
                user_id,
                self.settings.claim_amount,
                LedgerReason.CLAIM,
                updated.balance,
            )
            return updated

    async def can_afford(self, user_id: int, amount: int) -> bool:
        wallet = await self.get(user_id)
        return wallet.balance >= amount

    async def escrow(self, user_id: int, amount: int, game_id: UUID) -> GameWallet:
        async with self.db.session() as repos:
            return await self.escrow_within(repos, user_id, amount, game_id)

    async def escrow_within(self, repos: Repositories, user_id: int, amount: int, game_id: UUID) -> GameWallet:
        wallet = await self._deduct(repos, user_id, amount)
        if amount:
            await repos.wallets.add_ledger(user_id, -amount, LedgerReason.BET_ESCROW, wallet.balance, game_id=game_id)
        return wallet

    async def refund(self, user_id: int, amount: int, game_id: UUID) -> GameWallet:
        async with self.db.session() as repos:
            return await self.refund_within(repos, user_id, amount, game_id)

    async def refund_within(self, repos: Repositories, user_id: int, amount: int, game_id: UUID) -> GameWallet:
        wallet = await self._credit(repos, user_id, amount)
        if amount:
            await repos.wallets.add_ledger(user_id, amount, LedgerReason.BET_REFUND, wallet.balance, game_id=game_id)
        return wallet

    async def payout(
        self,
        user_id: int,
        amount: int,
        game_id: UUID | None,
        reason: LedgerReason = LedgerReason.GAME_PAYOUT,
    ) -> GameWallet:
        async with self.db.session() as repos:
            return await self.payout_within(repos, user_id, amount, game_id, reason)

    async def payout_within(
        self,
        repos: Repositories,
        user_id: int,
        amount: int,
        game_id: UUID | None,
        reason: LedgerReason = LedgerReason.GAME_PAYOUT,
    ) -> GameWallet:
        """Pay a gross amount and count it as earned. Engines own the multiplier."""
        wallet = await self._credit(repos, user_id, amount)
        if amount:
            await repos.wallets.add_ledger(user_id, amount, reason, wallet.balance, game_id=game_id)
        return wallet

    async def settle(self, user_id: int, game_id: UUID, gross: int, stake: int) -> GameWallet:
        async with self.db.session() as repos:
            return await self.settle_within(repos, user_id, game_id, gross, stake)

    async def settle_within(
        self,
        repos: Repositories,
        user_id: int,
        game_id: UUID,
        gross: int,
        stake: int,
    ) -> GameWallet:
        """Settlement fragment for the game service's single transaction.

        The stake portion is a refund; only the excess counts as lifetime winnings.
        """
        if gross <= 0:
            wallet = await repos.wallets.find(user_id)
            if wallet is None:
                raise RuntimeError(f"wallet {user_id} missing during settlement")
            return wallet

        winnings = max(gross - stake, 0)
        wallet = await repos.wallets.add_balance(user_id, gross, lifetime_delta=winnings)
        if wallet is None:
            raise RuntimeError(f"wallet {user_id} missing during settlement")
        await repos.wallets.add_ledger(
            user_id,
            gross,
            LedgerReason.GAME_SETTLEMENT,
            wallet.balance,
            game_id=game_id,
        )
        return wallet

    async def history(self, user_id: int, limit: int = 10) -> list[LedgerEntry]:
        async with self.db.session() as repos:
            await self.get_within(repos, user_id)
            return await repos.wallets.history(user_id, limit)

    async def prune_before(self, cutoff: datetime) -> int:
        async with self.db.session() as repos:
            return await repos.wallets.prune_before(cutoff)

    async def _deduct(self, repos: Repositories, user_id: int, amount: int) -> GameWallet:
        if amount < 0:
            raise ValueError("escrow amounts cannot be negative")
        await self.get_within(repos, user_id)
        if amount == 0:
            wallet = await repos.wallets.find(user_id)
            if wallet is None:
                raise RuntimeError(f"wallet {user_id} missing")
            return wallet

        wallet = await repos.wallets.deduct_if_covered(user_id, amount)
        if wallet is None:
            raise InsufficientFunds
        return wallet

    async def _credit(self, repos: Repositories, user_id: int, amount: int) -> GameWallet:
        if amount < 0:
            raise ValueError("credit amounts cannot be negative")
        await self.get_within(repos, user_id)
        wallet = await repos.wallets.find(user_id)
        if wallet is None:
            raise RuntimeError(f"wallet {user_id} missing")
        if amount == 0:
            return wallet

        updated = await repos.wallets.add_balance(user_id, amount)
        if updated is None:
            raise RuntimeError(f"wallet {user_id} missing")
        return updated
