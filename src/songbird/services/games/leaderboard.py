"""Ratings, per-game stats, and leaderboard rows."""

from structlog import BoundLogger

from songbird.db.models.games.game import GameStats
from songbird.db.session import Database, Repositories
from songbird.games import elo
from songbird.utils.logging import get_logger

DEFAULT_RATING = 1000


class LeaderboardService:
    def __init__(self, db: Database, logger: BoundLogger | None = None) -> None:
        self.db = db
        self.logger = logger or get_logger(__name__)

    async def rating(self, user_id: int, kind: str, guild_id: int | None = None) -> int:
        async with self.db.session() as repos:
            row = await repos.game_stats.find(user_id, kind, guild_id)
        return row.rating if row is not None else DEFAULT_RATING

    async def stats(self, user_id: int, kind: str, guild_id: int | None = None) -> GameStats | None:
        async with self.db.session() as repos:
            return await repos.game_stats.find(user_id, kind, guild_id)

    async def top(
        self,
        kind: str,
        guild_id: int | None = None,
        *,
        limit: int = 10,
        offset: int = 0,
    ) -> list[GameStats]:
        async with self.db.session() as repos:
            return await repos.game_stats.top(kind, guild_id, limit=limit, offset=offset)

    async def settle_within(
        self,
        repos: Repositories,
        *,
        kind: str,
        guild_id: int | None,
        seats: dict[int, int],
        outcomes: dict[int, str],
        rated: bool,
    ) -> dict[int, tuple[int, int]]:
        """Record one outcome per seat, both scopes, and return the primary rating change.

        The caller owns the transaction, so stats and ELO commit with the game row.
        """
        scopes: list[int | None] = [guild_id] if guild_id is not None else []
        scopes.append(None)

        primary: dict[int, tuple[int, int]] = {}
        for scope in scopes:
            before = {user_id: await repos.game_stats.find(user_id, kind, scope) for user_id in seats.values()}
            pair = list(seats.items())
            new_ratings: dict[int, int] = {}
            if rated and len(pair) == 2:
                (seat_a, user_a), (seat_b, user_b) = pair
                stats_a = before[user_a]
                stats_b = before[user_b]
                rating_a = stats_a.rating if stats_a is not None else DEFAULT_RATING
                rating_b = stats_b.rating if stats_b is not None else DEFAULT_RATING
                games_a = stats_a.games_played if stats_a is not None else 0
                games_b = stats_b.games_played if stats_b is not None else 0
                new_a, new_b = elo.apply(
                    rating_a,
                    rating_b,
                    _score(outcomes.get(seat_a)),
                    games_a=games_a,
                    games_b=games_b,
                )
                new_ratings[user_a] = new_a
                new_ratings[user_b] = new_b

            for seat, user_id in pair:
                existing = before[user_id]
                before_rating = existing.rating if existing is not None else DEFAULT_RATING
                after_rating = new_ratings.get(user_id, before_rating)
                outcome = outcomes.get(seat)
                await repos.game_stats.record(
                    user_id=user_id,
                    kind=kind,
                    guild_id=scope,
                    wins=1 if outcome == "win" else 0,
                    losses=1 if outcome in {"loss", "forfeit"} else 0,
                    draws=1 if outcome == "draw" else 0,
                    rating=after_rating,
                )
                if scope == guild_id and rated and user_id in new_ratings:
                    primary[user_id] = (before_rating, after_rating)

        return primary


def _score(outcome: str | None) -> float:
    if outcome == "win":
        return 1.0
    if outcome == "draw":
        return 0.5
    return 0.0
