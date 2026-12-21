"""Game lifecycle: lobby, active play, settlement, expiry, and erasure."""

import secrets
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from pydantic import BaseModel
from structlog import BoundLogger

from songbird.config import GamesSettings
from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus
from songbird.db.models.games.settings import GuildGamesSettings
from songbird.db.session import Database, Repositories
from songbird.games.base import (
    AlreadyJoined,
    AlreadyPlaying,
    Engine,
    GameContext,
    GameDisabled,
    GameMeta,
    GameStateVersionError,
    GuildDisabled,
    HostOnly,
    InvalidBet,
    InvalidMove,
    Kicked,
    LobbyClosed,
    LobbyFull,
    NotInvited,
    NotPlaying,
    StaleMove,
    UnknownGame,
    WagerCapExceeded,
    forfeit_finish,
    versus_payouts,
)
from songbird.services.games.leaderboard import LeaderboardService
from songbird.services.games.wallet import WalletService
from songbird.utils.logging import get_logger


class GameService:
    def __init__(
        self,
        db: Database,
        settings: GamesSettings,
        registry: Mapping[str, Engine],
        wallet: WalletService,
        leaderboard: LeaderboardService,
        logger: BoundLogger | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self._registry = registry
        self.wallet = wallet
        self.leaderboard = leaderboard
        self.logger = logger or get_logger(__name__)

    def engine(self, kind: str) -> Engine:
        engine = self._registry.get(kind)
        if engine is None:
            raise UnknownGame
        return engine

    def kinds(self) -> list[str]:
        return sorted(self._registry)

    def enabled(self, kind: str) -> bool:
        return kind in self._registry and kind not in set(self.settings.disabled_games)

    def meta(self, kind: str) -> GameMeta:
        return self.engine(kind).meta

    def enabled_metas(self) -> list[GameMeta]:
        """Every game a player can actually start, in stable order."""
        disabled = set(self.settings.disabled_games)
        return [engine.meta for kind, engine in sorted(self._registry.items()) if kind not in disabled]

    async def guild_settings(self, guild_id: int) -> GuildGamesSettings:
        async with self.db.session() as repos:
            await repos.guilds.mark_joined(guild_id)
            return await repos.games_settings.ensure(guild_id)

    async def set_guild_enabled(self, guild_id: int, enabled: bool) -> GuildGamesSettings:
        async with self.db.session() as repos:
            await repos.guilds.mark_joined(guild_id)
            await repos.games_settings.ensure(guild_id)
            return await repos.games_settings.set_enabled(guild_id, enabled)

    async def create_lobby(
        self,
        kind: str,
        host_id: int,
        guild_id: int | None,
        channel_id: int | None,
        *,
        stake: int = 0,
        start: int | None = None,
        invitee_id: int | None = None,
    ) -> GameSnapshot:
        engine = self._engine(kind)
        money = engine.meta.stakes_money
        if not self.settings.enabled:
            raise GameDisabled("Games are currently disabled.")
        if not self.enabled(kind):
            raise GameDisabled
        if invitee_id == host_id:
            raise InvalidMove("You cannot challenge yourself.")
        if guild_id is None and not engine.meta.dm:
            raise InvalidMove("That game cannot be played in direct messages.")
        if money and start is not None:
            raise InvalidBet("That game does not take a starting number.")
        if not money and start is not None and start < engine.meta.start_min:
            raise InvalidBet(f"The starting number must be at least {engine.meta.start_min}.")
        number = stake if money else (start if start is not None else engine.meta.start_default)

        async with self.db.session() as repos:
            await self._require_guild_enabled(repos, guild_id)
            if channel_id is not None and await repos.games.has_live_in_channel(channel_id, host_id):
                raise AlreadyPlaying

            await repos.users.ensure(host_id)
            if invitee_id is not None:
                await repos.users.ensure(invitee_id)
            if guild_id is not None:
                await repos.guilds.mark_joined(guild_id)

            wallet = await self.wallet.get_within(repos, host_id)
            if money:
                self._validate_bet(engine, number)
                self._require_wager_cap(number, wallet.balance)

            expires_at = self._now() + timedelta(minutes=self.settings.lobby_ttl_minutes)
            game = await repos.games.create(
                kind=kind,
                guild_id=guild_id,
                channel_id=channel_id,
                host_id=host_id,
                invitee_id=invitee_id,
                capacity=engine.meta.players,
                bet=number,
                expires_at=expires_at,
                schema_version=engine.schema_version,
            )
            await repos.games.add_player(game.game_id, host_id, seat=0, stake=number if money else 0)
            if money and number:
                await self.wallet.escrow_within(repos, host_id, number, game.game_id)
            return await repos.games.snapshot(game)

    async def join(self, game_id: UUID, user_id: int) -> GameSnapshot:
        if not self.settings.enabled:
            raise GameDisabled("Games are currently disabled.")
        async with self.db.session() as repos:
            game = await repos.games.lock(game_id)
            if game is None:
                raise LobbyClosed
            engine = self._engine(game.kind)
            await self._require_guild_enabled(repos, game.guild_id)

            if game.status is not GameStatus.LOBBY:
                raise LobbyClosed
            if game.invitee_id is not None and game.invitee_id != user_id:
                raise NotInvited
            if user_id in game.excluded_ids:
                raise Kicked

            players = await repos.games.players(game_id)
            if any(player.user_id == user_id for player in players):
                raise AlreadyJoined
            if len(players) >= game.capacity:
                raise LobbyFull
            if game.channel_id is not None and await repos.games.has_live_in_channel(game.channel_id, user_id):
                raise AlreadyPlaying

            await repos.users.ensure(user_id)
            money = self._bets_money(engine)
            wallet = await self.wallet.get_within(repos, user_id)
            if money:
                host = next((player for player in players if player.seat == 0), None)
                host_wallet = await self.wallet.get_within(repos, game.host_id) if game.host_id is not None else None
                host_effective = (
                    (host_wallet.balance + host.stake) if host_wallet is not None and host is not None else wallet.balance
                )
                self._require_wager_cap(game.bet, min(host_effective, wallet.balance))

            seat = self._free_seat(players, game.capacity)
            await repos.games.add_player(game_id, user_id, seat=seat, stake=game.bet if money else 0)
            if money and game.bet:
                await self.wallet.escrow_within(repos, user_id, game.bet, game_id)
            await repos.games.clear_invitee(game_id)

            updated = await repos.games.find(game_id)
            if updated is None:
                raise LobbyClosed
            return await repos.games.snapshot(updated)

    async def leave(self, game_id: UUID, user_id: int) -> GameSnapshot:
        async with self.db.session() as repos:
            game = await repos.games.lock(game_id)
            if game is None:
                raise LobbyClosed
            if game.status is not GameStatus.LOBBY:
                raise LobbyClosed

            players = await repos.games.players(game_id)
            player = next((candidate for candidate in players if candidate.user_id == user_id), None)
            if player is None:
                raise NotPlaying

            is_host = game.host_id == user_id or len(players) == 1
            if is_host:
                for seat_player in players:
                    if seat_player.stake:
                        await self.wallet.refund_within(repos, seat_player.user_id, seat_player.stake, game_id)
                game = await repos.games.update_status(game_id, GameStatus.ABANDONED)
            else:
                if player.stake:
                    await self.wallet.refund_within(repos, player.user_id, player.stake, game_id)
                await repos.games.remove_player(game_id, user_id)
                game = await repos.games.find(game_id)
                if game is None:
                    raise LobbyClosed
            return await repos.games.snapshot(game)

    async def kick(self, game_id: UUID, host_id: int, target_id: int) -> GameSnapshot:
        """Host-only: remove a seat, refund its stake, and bar that player from the table."""
        async with self.db.session() as repos:
            game = await repos.games.lock(game_id)
            if game is None:
                raise LobbyClosed
            if game.status is not GameStatus.LOBBY:
                raise LobbyClosed
            if game.host_id != host_id or target_id == host_id:
                raise HostOnly

            players = await repos.games.players(game_id)
            player = next((candidate for candidate in players if candidate.user_id == target_id), None)
            if player is None:
                raise NotPlaying

            if player.stake:
                await self.wallet.refund_within(repos, player.user_id, player.stake, game_id)
            await repos.games.remove_player(game_id, target_id)
            await repos.games.set_excluded_ids(game_id, [*game.excluded_ids, target_id])

            updated = await repos.games.find(game_id)
            if updated is None:
                raise LobbyClosed
            return await repos.games.snapshot(updated)

    async def start(self, game_id: UUID, host_id: int) -> GameSnapshot:
        async with self.db.session() as repos:
            game = await repos.games.lock(game_id)
            if game is None:
                raise LobbyClosed
            engine = self._engine(game.kind)
            if game.host_id != host_id:
                raise HostOnly
            if game.status is not GameStatus.LOBBY:
                raise LobbyClosed

            players = await repos.games.players(game_id)
            if len(players) != game.capacity:
                raise InvalidMove("Every seat must be filled before the game can start.")
            money = self._bets_money(engine)
            if money and game.bet and sum(player.stake for player in players) != game.bet * game.capacity:
                raise InvalidMove("The pot is not fully escrowed.")

            state = engine.initial(
                [player.user_id for player in players],
                seed=secrets.token_hex(16),
                bet=game.bet if money else 0,
                start=game.bet if not money else None,
                context=GameContext(now=self._now()),
            )
            finish = engine.finish(state)
            expires_at = self._now() + timedelta(minutes=self._ttl_minutes(engine))
            updated = await repos.games.update_state(
                game_id,
                game.state_version,
                state=state.model_dump(mode="json"),
                status=GameStatus.FINISHED if finish is not None else GameStatus.ACTIVE,
                schema_version=engine.schema_version,
                expires_at=expires_at,
            )
            if updated is None:
                raise StaleMove
            if finish is not None:
                await self._settle(repos, updated, engine, players, finish.seats, finish.payouts, finish.reason)
            return await repos.games.snapshot(updated)

    async def play(
        self,
        game_id: UUID,
        user_id: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> GameSnapshot:
        async with self.db.session() as repos:
            game = await repos.games.find(game_id)
            if game is None:
                raise LobbyClosed
            engine = self._engine(game.kind)
            if game.status is not GameStatus.ACTIVE:
                raise LobbyClosed

            players = await repos.games.players(game_id)
            player = next((candidate for candidate in players if candidate.user_id == user_id), None)
            if player is None:
                raise NotPlaying

            try:
                state = self._load_state(engine, game)
            except GameStateVersionError:
                self.logger.error(
                    "Game state version is newer than the engine",
                    game_id=str(game_id),
                    kind=game.kind,
                    schema_version=game.schema_version,
                    engine_version=engine.schema_version,
                )
                for seat_player in players:
                    if seat_player.stake:
                        await self.wallet.refund_within(repos, seat_player.user_id, seat_player.stake, game_id)
                expired = await repos.games.update_status(game_id, GameStatus.EXPIRED)
                return await repos.games.snapshot(expired)

            extra = engine.extra_stake(state, action)
            new_state = engine.act(state, player.seat, action, context=context or GameContext(now=self._now()))
            if extra:
                # The escrow and the state write share a transaction, so a failed
                # double leaves both the balance and the hand untouched.
                await self.wallet.escrow_within(repos, user_id, extra, game_id)
                await repos.games.add_stake(game_id, player.seat, extra)
                players = await repos.games.players(game_id)
            finish = engine.finish(new_state)

            updated = await repos.games.update_state(
                game_id,
                game.state_version,
                state=new_state.model_dump(mode="json"),
                status=GameStatus.FINISHED if finish is not None else GameStatus.ACTIVE,
                schema_version=engine.schema_version,
            )
            if updated is None:
                raise StaleMove

            if finish is not None:
                await self._settle(repos, updated, engine, players, finish.seats, finish.payouts, finish.reason)
            return await repos.games.snapshot(updated)

    async def resign(self, game_id: UUID, user_id: int) -> GameSnapshot:
        return await self._conclude(game_id, user_id)

    async def claim_idle(self, game_id: UUID, user_id: int) -> GameSnapshot:
        return await self._conclude(game_id, user_id, idle=True)

    async def expire_due(self, now: datetime) -> list[GameSnapshot]:
        async with self.db.session() as repos:
            expired = await repos.games.claim_expired(now)
            snapshots: list[GameSnapshot] = []
            for game in expired:
                players = await repos.games.players(game.game_id)
                for player in players:
                    if player.stake:
                        await self.wallet.refund_within(repos, player.user_id, player.stake, game.game_id)
                snapshots.append(await repos.games.snapshot(game))
        if snapshots:
            self.logger.info("Expired games", count=len(snapshots))
        return snapshots

    async def abandon_for_user(self, user_id: int) -> int:
        """Erasure hook: refund every live game this user is in, then let the caller delete them."""
        async with self.db.session() as repos:
            abandoned = 0
            for live in await repos.games.live_for_user(user_id):
                game = await repos.games.lock(live.game_id)
                if game is None or game.status not in {GameStatus.LOBBY, GameStatus.ACTIVE}:
                    continue
                for player in await repos.games.players(game.game_id):
                    if player.stake:
                        await self.wallet.refund_within(repos, player.user_id, player.stake, game.game_id)
                await repos.games.update_status(game.game_id, GameStatus.ABANDONED)
                abandoned += 1
        if abandoned:
            self.logger.info("Abandoned games for erased user", user_id=user_id, count=abandoned)
        return abandoned

    async def open_games(self) -> list[GameSnapshot]:
        async with self.db.session() as repos:
            return [await repos.games.snapshot(game) for game in await repos.games.open_games(self._now())]

    async def get(self, game_id: UUID) -> GameSnapshot | None:
        async with self.db.session() as repos:
            game = await repos.games.find(game_id)
            return await repos.games.snapshot(game) if game is not None else None

    async def live_game(self, kind: str, user_id: int) -> Game | None:
        """The caller's live game of one kind, oldest first.

        A solo board lives on whatever message started it, so the caller needs
        the game row (channel included) to resume it or refuse elsewhere.
        """
        async with self.db.session() as repos:
            return next((game for game in await repos.games.live_for_user(user_id) if game.kind == kind), None)

    def state(self, game: Game) -> BaseModel:
        """Load a stored state, migrating it forward from an older schema version."""
        return self._load_state(self._engine(game.kind), game)

    async def attach_board(self, game_id: UUID, channel_id: int, message_id: int) -> GameSnapshot:
        async with self.db.session() as repos:
            game = await repos.games.set_board_message(game_id, channel_id, message_id)
            return await repos.games.snapshot(game)

    async def attach_seat_board(self, game_id: UUID, seat: int, channel_id: int, message_id: int) -> GameSnapshot:
        async with self.db.session() as repos:
            await repos.games.upsert_seat_message(game_id, seat, channel_id, message_id)
            game = await repos.games.find(game_id)
            if game is None:
                raise LobbyClosed
            return await repos.games.snapshot(game)

    async def prune(self, now: datetime) -> tuple[int, int]:
        cutoff = now - timedelta(days=self.settings.match_retention_days)
        async with self.db.session() as repos:
            games = await repos.games.prune_finished_before(cutoff)
            ledger = await repos.wallets.prune_before(cutoff)
        if games or ledger:
            self.logger.info("Pruned game history", games=games, ledger_entries=ledger)
        return games, ledger

    async def _conclude(self, game_id: UUID, user_id: int, *, idle: bool = False) -> GameSnapshot:
        async with self.db.session() as repos:
            game = await repos.games.lock(game_id)
            if game is None:
                raise LobbyClosed
            engine = self._engine(game.kind)
            if game.status is not GameStatus.ACTIVE:
                raise LobbyClosed

            players = await repos.games.players(game_id)
            player = next((candidate for candidate in players if candidate.user_id == user_id), None)
            if player is None:
                raise NotPlaying

            if len(players) == 1:
                # A solo quit has no opponent: treat it as an abandonment and refund.
                if player.stake:
                    await self.wallet.refund_within(repos, player.user_id, player.stake, game_id)
                abandoned = await repos.games.update_status(game_id, GameStatus.ABANDONED)
                return await repos.games.snapshot(abandoned)

            if idle:
                stale_after = timedelta(minutes=self.settings.idle_claim_minutes)
                if self._now() - game.updated_at <= stale_after:
                    raise InvalidMove("That game is still active.")
                others = [candidate for candidate in players if candidate.user_id != user_id]
                if len(others) != 1:
                    raise InvalidMove("Idle claims are only supported for two-player games.")
                resigning_seat = others[0].seat
            else:
                resigning_seat = player.seat

            finish = forfeit_finish(
                [candidate.seat for candidate in players],
                {candidate.seat: candidate.stake for candidate in players},
                resigning_seat,
            )
            updated = await repos.games.update_state(
                game_id,
                game.state_version,
                state=game.state,
                status=GameStatus.FINISHED,
                schema_version=game.schema_version,
            )
            if updated is None:
                raise StaleMove
            await self._settle(repos, updated, engine, players, finish.seats, finish.payouts, finish.reason)
            return await repos.games.snapshot(updated)

    async def _settle(
        self,
        repos: Repositories,
        game: Game,
        engine: Engine,
        players: list[GamePlayer],
        outcomes: dict[int, str],
        payouts: dict[int, int] | None,
        reason: str,
    ) -> None:
        if payouts is None:
            payouts = versus_payouts(outcomes, {player.seat: player.stake for player in players})
        await repos.games.set_outcomes(game.game_id, outcomes)
        ratings = await self.leaderboard.settle_within(
            repos,
            kind=game.kind,
            guild_id=game.guild_id,
            seats={player.seat: player.user_id for player in players},
            outcomes=outcomes,
            rated=engine.meta.rated,
        )
        for player in players:
            if player.user_id in ratings:
                before, after = ratings[player.user_id]
                await repos.games.set_player_rating(game.game_id, player.seat, before, after)
            await self.wallet.settle_within(
                repos,
                player.user_id,
                game.game_id,
                payouts.get(player.seat, 0),
                player.stake,
            )
        self.logger.info("Game settled", game_id=str(game.game_id), kind=game.kind, reason=reason)

    @staticmethod
    def _load_state(engine: Engine, game: Game) -> BaseModel:
        version = game.schema_version
        if version > engine.schema_version:
            raise GameStateVersionError
        raw: dict[str, Any] = dict(game.state)
        while version < engine.schema_version:
            raw = engine.migrate(raw, version)
            version += 1
        return cast(BaseModel, engine.state_model.model_validate(raw))

    def _engine(self, kind: str) -> Engine:
        return self.engine(kind)

    async def _require_guild_enabled(self, repos: Repositories, guild_id: int | None) -> None:
        if guild_id is None:
            return
        settings = await repos.games_settings.find(guild_id)
        if settings is not None and not settings.enabled:
            raise GuildDisabled

    @staticmethod
    def _bets_money(engine: Engine) -> bool:
        """A free versus table stores a game number in ``bet``; it never touches wallets."""
        return engine.meta.stakes_money

    def _validate_bet(self, engine: Engine, bet: int) -> None:
        if bet < 0:
            raise InvalidBet
        if bet == 0:
            if engine.meta.requires_bet:
                raise InvalidBet(f"The minimum bet is {engine.meta.min_bet} eddies.")
            return
        if not engine.meta.stakes_money:
            raise InvalidBet("That game does not take bets.")
        if bet < engine.meta.min_bet:
            raise InvalidBet(f"The minimum bet is {engine.meta.min_bet} eddies.")

    def _require_wager_cap(self, bet: int, effective_balance: int) -> None:
        if bet == 0:
            return
        cap = effective_balance * self.settings.wager_cap_percent // 100
        if bet > cap:
            raise WagerCapExceeded(f"The most you can bet is {cap} eddies.")

    @staticmethod
    def _free_seat(players: list[GamePlayer], capacity: int) -> int:
        taken = {player.seat for player in players}
        return next(seat for seat in range(capacity) if seat not in taken)

    def _ttl_minutes(self, engine: Engine) -> int:
        return engine.meta.ttl_minutes or self.settings.game_ttl_hours * 60

    @staticmethod
    def _now() -> datetime:
        return datetime.now(UTC)
