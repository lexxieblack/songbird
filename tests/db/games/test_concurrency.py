"""Optimistic concurrency: a write against a stale state_version loses."""

import pytest

from songbird.db.models.games.game import GameStatus
from songbird.db.session import Database
from tests.support.games import DummyState, make_harness

pytestmark = pytest.mark.db


async def test_second_write_with_the_same_version_returns_none(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=0)

    state = DummyState(bet=0, moves=1, next_seat=1)
    async with db.session() as repos:
        first = await repos.games.update_state(
            started.game.game_id,
            started.game.state_version,
            state=state.model_dump(mode="json"),
            status=GameStatus.ACTIVE,
            schema_version=1,
        )

    async with db.session() as repos:
        second = await repos.games.update_state(
            started.game.game_id,
            started.game.state_version,
            state=state.model_dump(mode="json"),
            status=GameStatus.ACTIVE,
            schema_version=1,
        )

    assert first is not None
    assert second is None


async def test_the_version_increases_by_exactly_one(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=0)

    after = await harness.game.play(started.game.game_id, 1, "pass")

    assert after.game.state_version == started.game.state_version + 1
