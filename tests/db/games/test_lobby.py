"""Lobby lifecycle, escrow, capacity, challenges, and gating."""

import pytest

from songbird.db.models.games.game import GameStatus
from songbird.db.session import Database
from songbird.games.base import (
    AlreadyPlaying,
    GameDisabled,
    GuildDisabled,
    HostOnly,
    InvalidMove,
    Kicked,
    LobbyFull,
    NotInvited,
    WagerCapExceeded,
)
from tests.support.games import make_games_settings, make_harness

pytestmark = pytest.mark.db


async def test_create_lobby_escrows_the_host_and_waits(db: Database) -> None:
    harness = make_harness(db)

    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=100)

    assert lobby.game.status is GameStatus.LOBBY
    assert lobby.players[0].user_id == 1
    assert lobby.players[0].stake == 100
    assert (await harness.wallet.get(1)).balance == 400


async def test_join_fills_the_table_and_refuses_a_third_player(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=100)

    joined = await harness.game.join(lobby.game.game_id, 2)

    assert joined.game.invitee_id is None
    assert [player.user_id for player in joined.players] == [1, 2]
    assert (await harness.wallet.get(2)).balance == 400

    with pytest.raises(LobbyFull):
        await harness.game.join(lobby.game.game_id, 3)


async def test_only_the_host_can_start(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)
    await harness.game.join(lobby.game.game_id, 2)

    with pytest.raises(HostOnly):
        await harness.game.start(lobby.game.game_id, 2)

    started = await harness.game.start(lobby.game.game_id, 1)
    assert started.game.status is GameStatus.ACTIVE
    assert started.game.state["next_seat"] == 0
    assert started.game.expires_at > lobby.game.expires_at


async def test_start_requires_a_full_table(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)

    with pytest.raises(InvalidMove, match="Every seat"):
        await harness.game.start(lobby.game.game_id, 1)


async def test_a_joiner_leaving_refunds_and_frees_the_seat(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=100)
    await harness.game.join(lobby.game.game_id, 2)

    after = await harness.game.leave(lobby.game.game_id, 2)

    assert after.game.status is GameStatus.LOBBY
    assert [player.user_id for player in after.players] == [1]
    assert (await harness.wallet.get(2)).balance == 500


async def test_host_kick_refunds_and_bars_the_table(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=100)
    await harness.game.join(lobby.game.game_id, 2)

    after = await harness.game.kick(lobby.game.game_id, 1, 2)

    assert [player.user_id for player in after.players] == [1]
    assert after.game.excluded_ids == [2]
    assert (await harness.wallet.get(2)).balance == 500

    with pytest.raises(Kicked):
        await harness.game.join(lobby.game.game_id, 2)


async def test_only_the_host_can_kick(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=100)
    await harness.game.join(lobby.game.game_id, 2)

    with pytest.raises(HostOnly):
        await harness.game.kick(lobby.game.game_id, 2, 1)
    with pytest.raises(HostOnly):
        await harness.game.kick(lobby.game.game_id, 1, 1)

    assert (await harness.wallet.get(2)).balance == 400


async def test_a_host_leaving_cancels_and_refunds_everyone(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=100)
    await harness.game.join(lobby.game.game_id, 2)

    after = await harness.game.leave(lobby.game.game_id, 1)

    assert after.game.status is GameStatus.ABANDONED
    assert (await harness.wallet.get(1)).balance == 500
    assert (await harness.wallet.get(2)).balance == 500


async def test_a_direct_challenge_accepts_only_the_invitee(db: Database) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0, invitee_id=2)

    with pytest.raises(NotInvited):
        await harness.game.join(lobby.game.game_id, 3)

    joined = await harness.game.join(lobby.game.game_id, 2)
    assert joined.game.invitee_id is None


async def test_wager_cap_is_enforced_at_creation(db: Database) -> None:
    harness = make_harness(db, wager_cap_percent=10)

    with pytest.raises(WagerCapExceeded):
        await harness.game.create_lobby("dummy", 1, 1, 1000, stake=100)

    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=50)
    assert lobby.game.bet == 50


async def test_guild_toggle_blocks_new_lobbies(db: Database) -> None:
    harness = make_harness(db)
    await harness.game.set_guild_enabled(1, False)

    with pytest.raises(GuildDisabled):
        await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)


async def test_one_live_game_per_user_per_channel(db: Database) -> None:
    harness = make_harness(db)
    await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)

    with pytest.raises(AlreadyPlaying):
        await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)


async def test_global_switch_blocks_new_lobbies(db: Database) -> None:
    harness = make_harness(db, enabled=False)

    with pytest.raises(GameDisabled):
        await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)


async def test_disabled_game_is_rejected(db: Database) -> None:
    harness = make_harness(db, disabled_games=["dummy"])

    with pytest.raises(GameDisabled):
        await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)


async def test_defaults_match_the_plan() -> None:
    settings = make_games_settings()

    assert settings.starting_balance == 500
    assert settings.claim_amount == 100
    assert settings.wager_cap_percent == 100
