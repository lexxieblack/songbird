"""A deterministic two-seat engine and a wired harness for game tests."""

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from songbird.config import GamesSettings
from songbird.db.session import Database
from songbird.games.base import BaseEngine, Engine, Finish, GameContext, GameMeta, InvalidMove, NotYourTurn, versus_payouts
from songbird.services.games.daily import DailyService
from songbird.services.games.game import GameService
from songbird.services.games.leaderboard import LeaderboardService
from songbird.services.games.wallet import WalletService


class DummyState(BaseModel):
    moves: int = 0
    next_seat: int = 0
    bet: int = 0
    winner: int | None = None


class DummyEngine(BaseEngine):
    meta = GameMeta(kind="dummy", name="Dummy", emoji="🧪", players=2, min_bet=1)
    state_model: type[BaseModel] = DummyState
    schema_version = 1

    def initial(
        self,
        players: list[int],
        *,
        seed: str,
        bet: int,
        context: GameContext | None = None,
    ) -> BaseModel:
        del seed, context
        if len(players) != 2:
            raise InvalidMove("dummy needs two players")
        return DummyState(bet=bet)

    def act(
        self,
        state: BaseModel,
        seat: int,
        action: str,
        *,
        context: GameContext | None = None,
    ) -> BaseModel:
        del context
        if not isinstance(state, DummyState):
            raise InvalidMove("wrong state")
        if state.winner is not None:
            raise InvalidMove("the game is over")
        if seat != state.next_seat:
            raise NotYourTurn

        if action == "win":
            return state.model_copy(update={"moves": state.moves + 1, "winner": seat, "next_seat": -1})
        if action == "pass":
            return state.model_copy(update={"moves": state.moves + 1, "next_seat": 1 - seat})
        raise InvalidMove

    def finish(self, state: BaseModel) -> Finish | None:
        if not isinstance(state, DummyState) or state.winner is None:
            return None
        seats = {
            0: "win" if state.winner == 0 else "loss",
            1: "win" if state.winner == 1 else "loss",
        }
        return Finish(
            seats=seats,
            payouts=versus_payouts(seats, {0: state.bet, 1: state.bet}),
            reason="complete",
        )

    def public_text(self, state: BaseModel) -> str:
        if not isinstance(state, DummyState):
            return ""
        return f"moves={state.moves} winner={state.winner}"


@dataclass
class GamesHarness:
    settings: GamesSettings
    wallet: WalletService
    leaderboard: LeaderboardService
    game: GameService
    daily: DailyService
    registry: dict[str, Engine] = field(default_factory=dict)

    async def start_bet_game(self, host_id: int = 1, joiner_id: int = 2, bet: int = 100, guild_id: int = 1) -> Any:
        lobby = await self.game.create_lobby("dummy", host_id, guild_id, 1000, bet)
        await self.game.join(lobby.game.game_id, joiner_id)
        return await self.game.start(lobby.game.game_id, host_id)


def make_games_settings(**overrides: Any) -> GamesSettings:
    values: dict[str, Any] = {
        "starting_balance": 500,
        "claim_amount": 100,
        "wager_cap_percent": 100,
        "lobby_ttl_minutes": 30,
        "game_ttl_hours": 24,
        "idle_claim_minutes": 10,
        "match_retention_days": 90,
    }
    values.update(overrides)
    return GamesSettings(**values)


def make_harness(db: Database, *, registry: dict[str, Engine] | None = None, **overrides: Any) -> GamesHarness:
    settings = make_games_settings(**overrides)
    engines: dict[str, Engine] = registry or {"dummy": DummyEngine()}
    wallet = WalletService(db, settings)
    leaderboard = LeaderboardService(db)
    game = GameService(db, settings, engines, wallet, leaderboard)
    daily = DailyService(db, settings, wallet)
    return GamesHarness(
        settings=settings,
        wallet=wallet,
        leaderboard=leaderboard,
        game=game,
        daily=daily,
        registry=engines,
    )
