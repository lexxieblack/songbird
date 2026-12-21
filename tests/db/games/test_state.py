"""State round-trips and unknown schema versions expire instead of crashing."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from songbird.db.models.games.game import Game, GameStatus, Outcome
from songbird.db.session import Database
from songbird.games.base import LobbyClosed
from songbird.services.games.game import GameService
from tests.support.games import DummyEngine, DummyState, make_harness

pytestmark = pytest.mark.db


async def test_state_round_trips_through_jsonb(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=100)

    assert started.game.state == {"moves": 0, "next_seat": 0, "bet": 100, "winner": None}
    assert started.game.schema_version == 1

    after = await harness.game.play(started.game.game_id, 1, "pass")

    assert after.game.state["moves"] == 1
    assert after.game.state["next_seat"] == 1
    assert after.game.state_version == started.game.state_version + 1


async def test_finish_records_outcomes_and_settles_exactly_once(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=100)

    finished = await harness.game.play(started.game.game_id, 1, "win")

    assert finished.game.status is GameStatus.FINISHED
    outcomes = {player.seat: player.outcome for player in finished.players}
    assert outcomes == {0: Outcome.WIN, 1: Outcome.LOSS}
    assert (await harness.wallet.get(1)).balance == 600
    assert (await harness.wallet.get(2)).balance == 400

    with pytest.raises(LobbyClosed):
        await harness.game.play(started.game.game_id, 1, "pass")


async def test_a_future_schema_version_expires_and_refunds(db: Database) -> None:
    harness = make_harness(db)
    started = await harness.start_bet_game(bet=100)

    async with db.session() as repos:
        await repos.session.execute(
            text("UPDATE game SET schema_version = 2 WHERE game_id = :id"),
            {"id": started.game.game_id},
        )

    after = await harness.game.play(started.game.game_id, 1, "pass")

    assert after.game.status is GameStatus.EXPIRED
    assert (await harness.wallet.get(1)).balance == 500
    assert (await harness.wallet.get(2)).balance == 500


def test_an_older_schema_version_is_migrated() -> None:
    class MigratedEngine(DummyEngine):
        schema_version = 2

        def migrate(self, raw: dict[str, object], from_version: int) -> dict[str, object]:
            assert from_version == 1
            return {**raw, "migrated": True}

    now = datetime.now(UTC)
    game = Game(
        game_id=uuid4(),
        kind="dummy",
        guild_id=None,
        channel_id=None,
        message_id=None,
        host_id=None,
        invitee_id=None,
        capacity=2,
        bet=0,
        status=GameStatus.ACTIVE,
        state={"moves": 0, "next_seat": 0, "bet": 0, "winner": None},
        state_version=0,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(hours=1),
    )

    loaded = GameService._load_state(MigratedEngine(), game)

    assert isinstance(loaded, DummyState)
