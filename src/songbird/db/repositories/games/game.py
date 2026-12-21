from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.games.game import (
    Game,
    GameMessage,
    GamePlayer,
    GameSnapshot,
    GameStatus,
    game_message_table,
    game_player_table,
    game_table,
)
from songbird.utils.id_factory import make_id


@dataclass
class GameRepository:
    session: AsyncSession

    async def create(
        self,
        *,
        kind: str,
        guild_id: int | None,
        channel_id: int | None,
        host_id: int,
        invitee_id: int | None,
        capacity: int,
        bet: int,
        expires_at: datetime,
        schema_version: int = 1,
    ) -> Game:
        stmt = (
            pg_insert(game_table)
            .values(
                game_id=make_id(),
                kind=kind,
                guild_id=guild_id,
                channel_id=channel_id,
                host_id=host_id,
                invitee_id=invitee_id,
                capacity=capacity,
                bet=bet,
                expires_at=expires_at,
                schema_version=schema_version,
            )
            .returning(game_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return Game.model_validate(row)

    async def find(self, game_id: UUID) -> Game | None:
        stmt = select(game_table).where(game_table.c.game_id == game_id)
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return Game.model_validate(row) if row is not None else None

    async def lock(self, game_id: UUID) -> Game | None:
        """Load a row and hold it for the rest of the transaction."""
        stmt = select(game_table).where(game_table.c.game_id == game_id).with_for_update()
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return Game.model_validate(row) if row is not None else None

    async def players(self, game_id: UUID) -> list[GamePlayer]:
        stmt = select(game_player_table).where(game_player_table.c.game_id == game_id).order_by(game_player_table.c.seat)
        rows = (await self.session.execute(stmt)).mappings()
        return [GamePlayer.model_validate(row) for row in rows]

    async def add_player(self, game_id: UUID, user_id: int, seat: int, stake: int) -> GamePlayer:
        stmt = (
            pg_insert(game_player_table)
            .values(game_id=game_id, user_id=user_id, seat=seat, stake=stake)
            .returning(game_player_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return GamePlayer.model_validate(row)

    async def add_stake(self, game_id: UUID, seat: int, amount: int) -> GamePlayer:
        """Raise a seat's escrowed stake, e.g. when a hand doubles down."""
        stmt = (
            update(game_player_table)
            .where(game_player_table.c.game_id == game_id, game_player_table.c.seat == seat)
            .values(stake=game_player_table.c.stake + amount)
            .returning(game_player_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return GamePlayer.model_validate(row)

    async def remove_player(self, game_id: UUID, user_id: int) -> bool:
        stmt = (
            delete(game_player_table)
            .where(game_player_table.c.game_id == game_id, game_player_table.c.user_id == user_id)
            .returning(game_player_table.c.user_id)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None

    async def messages(self, game_id: UUID) -> list[GameMessage]:
        stmt = select(game_message_table).where(game_message_table.c.game_id == game_id).order_by(game_message_table.c.seat)
        rows = (await self.session.execute(stmt)).mappings()
        return [GameMessage.model_validate(row) for row in rows]

    async def set_board_message(self, game_id: UUID, channel_id: int, message_id: int) -> Game:
        stmt = (
            update(game_table)
            .where(game_table.c.game_id == game_id)
            .values(channel_id=channel_id, message_id=message_id)
            .returning(game_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return Game.model_validate(row)

    async def upsert_seat_message(self, game_id: UUID, seat: int, channel_id: int, message_id: int) -> GameMessage:
        stmt = (
            pg_insert(game_message_table)
            .values(game_id=game_id, seat=seat, channel_id=channel_id, message_id=message_id)
            .on_conflict_do_update(
                index_elements=[game_message_table.c.game_id, game_message_table.c.seat],
                set_={"channel_id": channel_id, "message_id": message_id},
            )
            .returning(game_message_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return GameMessage.model_validate(row)

    async def clear_invitee(self, game_id: UUID) -> None:
        stmt = update(game_table).where(game_table.c.game_id == game_id).values(invitee_id=None)
        await self.session.execute(stmt)

    async def set_excluded_ids(self, game_id: UUID, user_ids: list[int]) -> Game:
        """Replace the lobby's kick list. Callers mutate under a row lock."""
        stmt = update(game_table).where(game_table.c.game_id == game_id).values(excluded_ids=user_ids).returning(game_table)
        row = (await self.session.execute(stmt)).mappings().one()
        return Game.model_validate(row)

    async def update_state(
        self,
        game_id: UUID,
        expected_version: int,
        *,
        state: dict[str, Any],
        status: GameStatus,
        schema_version: int,
        expires_at: datetime | None = None,
    ) -> Game | None:
        """Optimistic write: ``None`` means another move landed first."""
        values: dict[str, Any] = {
            "state": state,
            "state_version": game_table.c.state_version + 1,
            "status": status,
            "schema_version": schema_version,
            "updated_at": func.now(),
        }
        if expires_at is not None:
            values["expires_at"] = expires_at

        stmt = (
            update(game_table)
            .where(game_table.c.game_id == game_id, game_table.c.state_version == expected_version)
            .values(values)
            .returning(game_table)
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return Game.model_validate(row) if row is not None else None

    async def update_status(self, game_id: UUID, status: GameStatus) -> Game:
        stmt = (
            update(game_table)
            .where(game_table.c.game_id == game_id)
            .values(status=status, updated_at=func.now())
            .returning(game_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return Game.model_validate(row)

    async def set_outcomes(self, game_id: UUID, outcomes: dict[int, str]) -> None:
        for seat, outcome in outcomes.items():
            stmt = (
                update(game_player_table)
                .where(game_player_table.c.game_id == game_id, game_player_table.c.seat == seat)
                .values(outcome=outcome)
            )
            await self.session.execute(stmt)

    async def set_player_rating(self, game_id: UUID, seat: int, before: int, after: int) -> None:
        stmt = (
            update(game_player_table)
            .where(game_player_table.c.game_id == game_id, game_player_table.c.seat == seat)
            .values(rating_before=before, rating_after=after)
        )
        await self.session.execute(stmt)

    async def has_live_in_channel(self, channel_id: int, user_id: int) -> bool:
        stmt = (
            select(game_table.c.game_id)
            .join(game_player_table, game_player_table.c.game_id == game_table.c.game_id)
            .where(
                game_table.c.channel_id == channel_id,
                game_table.c.status.in_([GameStatus.LOBBY.value, GameStatus.ACTIVE.value]),
                game_player_table.c.user_id == user_id,
            )
            .limit(1)
        )
        return (await self.session.execute(stmt)).first() is not None

    async def live_for_user(self, user_id: int) -> list[Game]:
        stmt = (
            select(game_table)
            .join(game_player_table, game_player_table.c.game_id == game_table.c.game_id)
            .where(
                game_player_table.c.user_id == user_id,
                game_table.c.status.in_([GameStatus.LOBBY.value, GameStatus.ACTIVE.value]),
            )
            .order_by(game_table.c.game_id)
        )
        rows = (await self.session.execute(stmt)).mappings()
        return [Game.model_validate(row) for row in rows]

    async def open_games(self, now: datetime) -> list[Game]:
        stmt = (
            select(game_table)
            .where(
                game_table.c.status.in_([GameStatus.LOBBY.value, GameStatus.ACTIVE.value]),
                game_table.c.expires_at > now,
            )
            .order_by(game_table.c.game_id)
        )
        rows = (await self.session.execute(stmt)).mappings()
        return [Game.model_validate(row) for row in rows]

    async def claim_expired(self, now: datetime) -> list[Game]:
        """Flip every overdue live game to expired and return the rows exactly once."""
        stmt = (
            update(game_table)
            .where(
                game_table.c.status.in_([GameStatus.LOBBY.value, GameStatus.ACTIVE.value]),
                game_table.c.expires_at <= now,
            )
            .values(status=GameStatus.EXPIRED.value, updated_at=func.now())
            .returning(game_table)
        )
        rows = (await self.session.execute(stmt)).mappings()
        return [Game.model_validate(row) for row in rows]

    async def prune_finished_before(self, cutoff: datetime) -> int:
        stmt = delete(game_table).where(
            game_table.c.status.in_([GameStatus.FINISHED.value, GameStatus.EXPIRED.value, GameStatus.ABANDONED.value]),
            game_table.c.updated_at < cutoff,
        )
        result = await self.session.execute(stmt)
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def snapshot(self, game: Game) -> GameSnapshot:
        return GameSnapshot(
            game=game,
            players=await self.players(game.game_id),
            messages=await self.messages(game.game_id),
        )
