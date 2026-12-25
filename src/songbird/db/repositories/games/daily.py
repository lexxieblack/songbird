from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import and_, case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.games.daily import (
    DailyLeaderboardRow,
    DailyPlay,
    DailyResult,
    daily_play_table,
    daily_result_table,
)


@dataclass
class DailyResultRepository:
    session: AsyncSession

    async def find(self, day: date) -> DailyResult | None:
        stmt = select(daily_result_table).where(daily_result_table.c.puzzle_date == day)
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return DailyResult.model_validate(row) if row is not None else None

    async def get_or_create(self, day: date, answer: str) -> DailyResult:
        stmt = (
            pg_insert(daily_result_table)
            .values(puzzle_date=day, answer=answer)
            .on_conflict_do_nothing(index_elements=[daily_result_table.c.puzzle_date])
            .returning(daily_result_table)
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        if row is not None:
            return DailyResult.model_validate(row)

        found = await self.find(day)
        if found is None:
            raise RuntimeError(f"daily_result {day} disappeared during upsert")
        return found

    async def prune_before(self, cutoff: date) -> int:
        stmt = delete(daily_result_table).where(daily_result_table.c.puzzle_date < cutoff)
        result = await self.session.execute(stmt)
        return int(result.rowcount)  # type: ignore[attr-defined]


@dataclass
class DailyPlayRepository:
    session: AsyncSession

    async def find(self, user_id: int, day: date) -> DailyPlay | None:
        stmt = select(daily_play_table).where(
            daily_play_table.c.user_id == user_id,
            daily_play_table.c.puzzle_date == day,
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return DailyPlay.model_validate(row) if row is not None else None

    async def lock(self, user_id: int, day: date) -> DailyPlay:
        """Create today's row if needed and hold it for the rest of the transaction."""
        stmt = (
            select(daily_play_table)
            .where(
                daily_play_table.c.user_id == user_id,
                daily_play_table.c.puzzle_date == day,
            )
            .with_for_update()
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        if row is not None:
            return DailyPlay.model_validate(row)

        await self.session.execute(
            pg_insert(daily_play_table)
            .values(user_id=user_id, puzzle_date=day)
            .on_conflict_do_nothing(index_elements=[daily_play_table.c.user_id, daily_play_table.c.puzzle_date])
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return DailyPlay.model_validate(row)

    async def update(
        self,
        user_id: int,
        day: date,
        *,
        guesses: list[str],
        solved: bool,
        finished_at: datetime | None,
        streak_after: int,
    ) -> DailyPlay:
        stmt = (
            update(daily_play_table)
            .where(
                daily_play_table.c.user_id == user_id,
                daily_play_table.c.puzzle_date == day,
            )
            .values(
                guesses=guesses,
                solved=solved,
                finished_at=finished_at,
                streak_after=streak_after,
            )
            .returning(daily_play_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return DailyPlay.model_validate(row)

    async def count_solved(self, user_id: int) -> int:
        stmt = (
            select(func.count())
            .select_from(daily_play_table)
            .where(
                daily_play_table.c.user_id == user_id,
                daily_play_table.c.solved.is_(True),
            )
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def latest_solved(self, user_id: int) -> DailyPlay | None:
        stmt = (
            select(daily_play_table)
            .where(
                daily_play_table.c.user_id == user_id,
                daily_play_table.c.solved.is_(True),
            )
            .order_by(daily_play_table.c.puzzle_date.desc())
            .limit(1)
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return DailyPlay.model_validate(row) if row is not None else None

    async def leaderboard(
        self,
        day: date,
        user_ids: list[int] | None,
        *,
        limit: int,
        offset: int,
    ) -> list[DailyLeaderboardRow]:
        """Rank current streaks in SQL, returning one page of rows."""
        row_number = (
            func.row_number()
            .over(
                partition_by=daily_play_table.c.user_id,
                order_by=daily_play_table.c.puzzle_date.desc(),
            )
            .label("rn")
        )
        total_solved = func.count().over(partition_by=daily_play_table.c.user_id).label("total_solved")
        base = select(
            daily_play_table.c.user_id,
            daily_play_table.c.puzzle_date,
            daily_play_table.c.streak_after,
            daily_play_table.c.finished_at,
            total_solved,
            row_number,
        ).where(daily_play_table.c.solved.is_(True))
        if user_ids is not None:
            base = base.where(daily_play_table.c.user_id.in_(user_ids))

        ranked = base.subquery()
        seeds = select(ranked).where(ranked.c.rn == 1).subquery()
        today = daily_play_table.alias("today_play")
        current_streak = case(
            (
                and_(
                    today.c.user_id.is_not(None),
                    today.c.finished_at.is_not(None),
                    today.c.solved.is_(False),
                ),
                0,
            ),
            (seeds.c.puzzle_date.in_((day, day - timedelta(days=1))), seeds.c.streak_after),
            else_=0,
        ).label("current_streak")
        finished_today = case((seeds.c.puzzle_date == day, seeds.c.finished_at)).label("finished_today")
        stmt = (
            select(
                seeds.c.user_id,
                current_streak,
                seeds.c.total_solved,
                finished_today,
            )
            .select_from(
                seeds.outerjoin(
                    today,
                    and_(
                        today.c.user_id == seeds.c.user_id,
                        today.c.puzzle_date == day,
                    ),
                )
            )
            .order_by(
                current_streak.desc(),
                seeds.c.total_solved.desc(),
                finished_today.asc().nulls_last(),
            )
            .limit(limit)
            .offset(offset)
        )
        rows = (await self.session.execute(stmt)).mappings()
        return [DailyLeaderboardRow.model_validate(row) for row in rows]
