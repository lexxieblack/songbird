"""Games cog gating, wallet replies, settings, and lobby creation."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.cogs.games import GamesCog
from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus
from songbird.db.models.games.wallet import GameWallet
from songbird.games.base import UnknownGame
from songbird.ui.games.hub import GamesHubView, GamesSettingsView, WalletView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx
from tests.support.games import DummyEngine
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, toggle_in

pytestmark = pytest.mark.discord


def _fake(ctx: discord.ApplicationContext) -> FakeCtx:
    return cast(FakeCtx, ctx)


def _ctx(fake_ctx: discord.ApplicationContext, *, admin: bool = False) -> FakeCtx:
    ctx = _fake(fake_ctx)
    cast(Any, ctx.author).id = 7
    cast(Any, ctx.author).name = "tester"
    cast(Any, ctx.author).guild_permissions.administrator = admin
    cast(Any, ctx.guild).id = 1
    cast(Any, ctx.guild).name = "Test Guild"
    return ctx


def _snapshot() -> GameSnapshot:
    now = datetime.now(UTC)
    game = Game(
        game_id=uuid4(),
        kind="dummy",
        guild_id=1,
        channel_id=123,
        message_id=None,
        host_id=7,
        invitee_id=None,
        capacity=2,
        bet=50,
        status=GameStatus.LOBBY,
        state={},
        state_version=0,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now,
    )
    return GameSnapshot(
        game=game,
        players=[
            GamePlayer(
                game_id=game.game_id,
                user_id=7,
                seat=0,
                outcome=None,
                stake=50,
                rating_before=None,
                rating_after=None,
            )
        ],
    )


@pytest.fixture
def cog(fake_bot: SongbirdBot) -> GamesCog:
    return GamesCog(fake_bot)


async def test_games_disabled_blocks_every_entry_point(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    cog.settings.games.enabled = False
    ctx = _ctx(fake_ctx)

    await invoke(cog, "hub", fake_ctx)

    assert ctx.respond_calls[0]["args"] == ("Games are currently disabled.",)


async def test_claim_reports_when_already_claimed(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    services = cast(Any, cog.services)
    services.wallet.claim = AsyncMock(return_value=None)

    await invoke(cog, "claim", fake_ctx)

    assert ctx.followup.calls[0][1]["content"] == "You have already claimed today."


def test_claim_availability_tracks_the_utc_claim_date() -> None:
    today = datetime.now(UTC).date()
    claimed = GameWallet(
        user_id=7,
        balance=600,
        lifetime_earned=100,
        last_claim_on=today,
        updated_at=datetime.now(UTC),
    )
    unclaimed = claimed.model_copy(update={"last_claim_on": None})

    assert GamesCog._claim_available(claimed) is False
    assert GamesCog._claim_available(unclaimed) is True


async def test_claim_from_the_hub_keeps_a_back_button(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    _ctx(fake_ctx)
    wallet = GameWallet(
        user_id=7,
        balance=600,
        lifetime_earned=100,
        last_claim_on=None,
        updated_at=datetime.now(UTC),
    )
    services = cast(Any, cog.services)
    services.wallet.claim = AsyncMock(return_value=wallet)
    services.wallet.get = AsyncMock(return_value=wallet)
    services.wallet.history = AsyncMock(return_value=[])

    interaction = FakeInteraction()
    await cog._claim_and_show(as_interaction(interaction), 7)

    view = interaction.edit_original[-1]["view"]
    assert isinstance(view, WalletView)

    await button_in(view, "Back").callback(as_interaction(interaction))

    assert isinstance(interaction.edit_original[-1]["view"], GamesHubView)


async def test_guild_settings_requires_administrator(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx, admin=False)

    await invoke(cog, "settings_command", fake_ctx)

    assert ctx.respond_calls[0]["args"] == ("You do not have permission to use this command.",)
    assert ctx.defer_calls == []


async def test_guild_settings_toggle_updates_the_server(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx, admin=True)
    services = cast(Any, cog.services)
    services.game.guild_settings = AsyncMock(return_value=SimpleNamespace(enabled=True))
    services.game.set_guild_enabled = AsyncMock(return_value=SimpleNamespace(enabled=False))

    await invoke(cog, "settings_command", fake_ctx)

    view = ctx.followup.calls[0][1]["view"]
    assert isinstance(view, GamesSettingsView)

    interaction = FakeInteraction()
    await toggle_in(view, "Games enabled").callback(as_interaction(interaction))

    services.game.set_guild_enabled.assert_awaited_once_with(1, False)
    assert interaction.response.defer_calls


async def test_lobby_creates_escrows_and_attaches_the_board(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    _ctx(fake_ctx)
    snapshot = _snapshot()
    services = cast(Any, cog.services)
    services.games = {"dummy": DummyEngine()}
    services.game.create_lobby = AsyncMock(return_value=snapshot)
    services.game.meta = lambda _kind: DummyEngine().meta

    await invoke(cog, "lobby", fake_ctx, game="dummy", bet=50)

    services.game.create_lobby.assert_awaited_once_with("dummy", 7, 1, 123, 50)
    services.game.attach_board.assert_awaited_once_with(snapshot.game.game_id, 123, 999)


async def test_lobby_rejects_an_unknown_game(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)

    await invoke(cog, "lobby", fake_ctx, game="nope", bet=0)

    assert ctx.respond_calls[0]["embed"].title == "Error"


async def test_challenge_rejects_yourself(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)

    await invoke(cog, "challenge", fake_ctx, user=ctx.author, game="dummy", bet=0)

    assert ctx.respond_calls[0]["embed"].description == "You cannot challenge yourself."


async def test_service_errors_are_forwarded(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    services = cast(Any, cog.services)
    services.games = {"dummy": DummyEngine()}
    services.game.meta = lambda _kind: DummyEngine().meta
    services.game.create_lobby = AsyncMock(side_effect=UnknownGame)

    await invoke(cog, "lobby", fake_ctx, game="dummy", bet=0)

    assert ctx.respond_calls[0]["embed"].description == "Unknown game."
