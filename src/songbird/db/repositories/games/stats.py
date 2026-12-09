from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.games.game import GameStats, game_stats_table
from songbird.utils.id_factory import make_id


@dataclass
class GameStatsRepository:
    session: AsyncSession

    async def find(self, user_id: int, kind: str, guild_id: int | None) -> GameStats | None:
        stmt = select(game_stats_table).where(
            game_stats_table.c.user_id == user_id,
            game_stats_table.c.kind == kind,
            game_stats_table.c.guild_id.is_(None) if guild_id is None else game_stats_table.c.guild_id == guild_id,
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return GameStats.model_validate(row) if row is not None else None

    async def record(
        self,
        *,
        user_id: int,
        kind: str,
        guild_id: int | None,
        wins: int,
        losses: int,
        draws: int,
        rating: int,
    ) -> GameStats:
        values = {
            "stat_id": make_id(),
            "user_id": user_id,
            "kind": kind,
            "guild_id": guild_id,
            "wins": wins,
            "losses": losses,
            "draws": draws,
            "rating": rating,
        }
        if guild_id is None:
            stmt = (
                pg_insert(game_stats_table)
                .values(**values)
                .on_conflict_do_update(
                    index_elements=[game_stats_table.c.user_id, game_stats_table.c.kind],
                    index_where=game_stats_table.c.guild_id.is_(None),
                    set_={
                        "wins": game_stats_table.c.wins + wins,
                        "losses": game_stats_table.c.losses + losses,
                        "draws": game_stats_table.c.draws + draws,
                        "rating": rating,
                    },
                )
                .returning(game_stats_table)
            )
        else:
            stmt = (
                pg_insert(game_stats_table)
                .values(**values)
                .on_conflict_do_update(
                    index_elements=[
                        game_stats_table.c.user_id,
                        game_stats_table.c.kind,
                        game_stats_table.c.guild_id,
                    ],
                    index_where=game_stats_table.c.guild_id.is_not(None),
                    set_={
                        "wins": game_stats_table.c.wins + wins,
                        "losses": game_stats_table.c.losses + losses,
                        "draws": game_stats_table.c.draws + draws,
                        "rating": rating,
                    },
                )
                .returning(game_stats_table)
            )
        row = (await self.session.execute(stmt)).mappings().one()
        return GameStats.model_validate(row)

    async def top(
        self,
        kind: str,
        guild_id: int | None,
        *,
        limit: int,
        offset: int = 0,
    ) -> list[GameStats]:
        stmt = (
            select(game_stats_table)
            .where(
                game_stats_table.c.kind == kind,
                game_stats_table.c.guild_id.is_(None) if guild_id is None else game_stats_table.c.guild_id == guild_id,
            )
            .order_by(
                game_stats_table.c.rating.desc(),
                game_stats_table.c.wins.desc(),
                game_stats_table.c.stat_id,
            )
            .limit(limit)
            .offset(offset)
        )
        rows = (await self.session.execute(stmt)).mappings()
        return [GameStats.model_validate(row) for row in rows]
