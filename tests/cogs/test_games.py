"""Games cog gating, wallet replies, settings, and lobby creation."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, PropertyMock, patch
from uuid import uuid4

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.cogs.games import GamesCog
from songbird.db.models.games.daily import DailyLeaderboardRow, DailyStatus
from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus
from songbird.db.models.games.wallet import GameWallet
from songbird.games.base import GameMeta, UnknownGame
from songbird.games.battleship import BattleshipEngine
from songbird.ui.custom_components import ChannelSelect
from songbird.ui.games.blackjack import BetView
from songbird.ui.games.help import HelpView
from songbird.ui.games.hub import GamesHubView, GamesSettingsView, WalletView
from songbird.ui.games.lobby import WagerModal
from songbird.ui.games.transmission import DailyLeaderboardView, TransmissionView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx
from tests.support.games import DummyEngine
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, select_after, toggle_in

pytestmark = pytest.mark.discord


def _fake(ctx: discord.ApplicationContext) -> FakeCtx:
    return cast(FakeCtx, ctx)


class _Messageable(discord.abc.Messageable):
    """Just enough of a channel for the hub's public lobby post."""

    async def _get_channel(self) -> Any:
        return self

    async def send(self, *_args: Any, **_kwargs: Any) -> Any:
        return SimpleNamespace(id=4321)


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
    services.game.guild_settings = AsyncMock(return_value=SimpleNamespace(enabled=True, daily_channel_id=None))
    services.game.set_guild_enabled = AsyncMock(return_value=SimpleNamespace(enabled=False, daily_channel_id=None))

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
    services.game.create_lobby = AsyncMock(return_value=snapshot)
    services.game.meta = lambda _kind: DummyEngine().meta

    await invoke(cog, "lobby", fake_ctx, game="dummy", bet=50)

    services.game.create_lobby.assert_awaited_once_with("dummy", 7, 1, 123, stake=50, start=None)
    services.game.attach_board.assert_awaited_once_with(snapshot.game.game_id, 123, 999)


async def test_lobby_rejects_an_unknown_game(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    cast(Any, cog.services).game.enabled = lambda _kind: False

    await invoke(cog, "lobby", fake_ctx, game="nope", bet=0)

    assert ctx.respond_calls[0]["embed"].title == "Error"


async def test_challenge_pings_only_the_invitee(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    services = cast(Any, cog.services)
    services.game.meta = lambda _kind: DummyEngine().meta
    services.game.create_lobby = AsyncMock(return_value=_snapshot())
    invitee = SimpleNamespace(id=99, name="invitee", bot=False, mention="<@99>")

    await invoke(cog, "challenge", fake_ctx, user=invitee, game="dummy", bet=0)

    sent = ctx.followup.calls[0][1]
    assert "view" in sent
    assert sent["allowed_mentions"].to_dict()["parse"] == []

    ping = ctx.followup.calls[1][1]
    assert "<@99>" in ping["content"]
    mentions = ping["allowed_mentions"].to_dict()
    assert mentions["users"] == [99]
    assert mentions["parse"] == []


async def test_challenge_rejects_a_one_to_one_dm(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    cast(Any, ctx).guild = None
    cast(Any, ctx).channel = SimpleNamespace(type=discord.ChannelType.private)
    cast(Any, ctx.interaction).context = discord.InteractionContextType.bot_dm
    services = cast(Any, cog.services)
    services.game.meta = lambda _kind: DummyEngine().meta
    invitee = SimpleNamespace(id=99, name="invitee", bot=False, mention="<@99>")

    await invoke(cog, "challenge", fake_ctx, user=invitee, game="dummy", bet=0)

    assert "group DM" in ctx.respond_calls[0]["embed"].description
    services.game.create_lobby.assert_not_awaited()


async def test_challenge_in_a_group_dm_uses_one_shared_board(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    cast(Any, ctx).guild = None
    # Py-cord can fall back to a private-channel PartialMessageable when the group DM payload omits channel data.
    cast(Any, ctx).channel = SimpleNamespace(type=discord.ChannelType.private)
    cast(Any, ctx.interaction).context = discord.InteractionContextType.private_channel
    services = cast(Any, cog.services)
    snapshot = _snapshot()
    services.game.meta = lambda _kind: DummyEngine().meta
    services.game.create_lobby = AsyncMock(return_value=snapshot)
    invitee = SimpleNamespace(id=99, name="invitee", bot=False, mention="<@99>")

    await invoke(cog, "challenge", fake_ctx, user=invitee, game="dummy", bet=0)

    services.game.create_lobby.assert_awaited_once_with("dummy", 7, None, 123, stake=0, start=None, invitee_id=99)
    services.game.attach_board.assert_awaited_once_with(snapshot.game.game_id, 123, 999)
    services.game.attach_seat_board.assert_not_awaited()
    assert len(ctx.followup.calls) == 2
    assert "view" in ctx.followup.calls[0][1]
    assert "<@99>" in ctx.followup.calls[1][1]["content"]


async def test_challenge_rejects_yourself(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)

    await invoke(cog, "challenge", fake_ctx, user=ctx.author, game="dummy", bet=0)

    assert ctx.respond_calls[0]["embed"].description == "You cannot challenge yourself."


async def test_challenge_blocks_battleship_in_group_dms(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    cast(Any, ctx).guild = None
    cast(Any, ctx).channel = SimpleNamespace(type=discord.ChannelType.group)
    cast(Any, ctx.interaction).context = discord.InteractionContextType.private_channel
    services = cast(Any, cog.services)
    services.game.meta = lambda _kind: BattleshipEngine().meta
    invitee = SimpleNamespace(id=99, name="invitee", bot=False, mention="<@99>")

    await invoke(cog, "challenge", fake_ctx, user=invitee, game="battleship", bet=0)

    assert "direct messages" in ctx.respond_calls[0]["embed"].description
    services.game.create_lobby.assert_not_awaited()


async def test_hub_play_asks_for_a_wager_then_opens_the_lobby(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    _ctx(fake_ctx)
    snapshot = _snapshot()
    services = cast(Any, cog.services)
    services.game.create_lobby = AsyncMock(return_value=snapshot)
    services.game.meta = lambda _kind: DummyEngine().meta

    interaction = FakeInteraction(user_id=7)
    casts = cast(Any, interaction)
    casts.guild = SimpleNamespace(id=1)
    casts.channel_id = 123
    casts.channel = _Messageable()

    await cog._hub_lobby(as_interaction(interaction), 7, "connect4")

    modal = interaction.response.modals[0]
    assert isinstance(modal, WagerModal)
    modal.number.value = "250"

    submit = FakeInteraction(user_id=7)
    submit_casts = cast(Any, submit)
    submit_casts.guild = SimpleNamespace(id=1)
    submit_casts.channel_id = 123
    submit_casts.channel = _Messageable()
    await modal.callback(as_interaction(submit))

    services.game.create_lobby.assert_awaited_once_with("connect4", 7, 1, 123, stake=250, start=None)
    services.game.attach_board.assert_awaited_once_with(snapshot.game.game_id, 123, 4321)


async def test_hub_play_asks_for_a_starting_ceiling_on_a_free_table(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    _ctx(fake_ctx)
    snapshot = _snapshot()
    services = cast(Any, cog.services)
    services.game.create_lobby = AsyncMock(return_value=snapshot)
    services.game.meta = lambda kind: GameMeta(
        kind=kind,
        name="Deathroll (Free)",
        emoji="🎲",
        players=2,
        wagering=False,
        start_default=1000,
    )

    interaction = FakeInteraction(user_id=7)
    casts = cast(Any, interaction)
    casts.guild = SimpleNamespace(id=1)
    casts.channel_id = 123
    casts.channel = _Messageable()

    await cog._hub_lobby(as_interaction(interaction), 7, "deathroll_free")

    modal = interaction.response.modals[0]
    assert isinstance(modal, WagerModal)
    assert modal.number.value == "1000"
    modal.number.value = "500"

    submit = FakeInteraction(user_id=7)
    submit_casts = cast(Any, submit)
    submit_casts.guild = SimpleNamespace(id=1)
    submit_casts.channel_id = 123
    submit_casts.channel = _Messageable()
    await modal.callback(as_interaction(submit))

    services.game.create_lobby.assert_awaited_once_with("deathroll_free", 7, 1, 123, stake=0, start=500)


async def test_hub_play_opens_a_bet_panel_for_a_solo_game(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    _ctx(fake_ctx)
    services = cast(Any, cog.services)
    services.game.meta = lambda kind: GameMeta(kind=kind, name="Blackjack", emoji="🃏", players=1, house=True, rated=False)
    services.wallet.get = AsyncMock(
        return_value=GameWallet(
            user_id=7,
            balance=500,
            lifetime_earned=0,
            last_claim_on=None,
            updated_at=datetime.now(UTC),
        )
    )

    interaction = FakeInteraction(user_id=7)
    cast(Any, interaction).guild_id = 1
    await cog._hub_lobby(as_interaction(interaction), 7, "blackjack")

    services.game.create_lobby.assert_not_awaited()
    assert interaction.response.defer_calls == [{"ephemeral": True}]
    assert isinstance(interaction.edit_original[0]["view"], BetView)


def _tictactoe_solo_hub(cog: GamesCog, fake_ctx: discord.ApplicationContext, *, live: Game | None) -> FakeInteraction:
    _ctx(fake_ctx)
    services = cast(Any, cog.services)
    services.game.meta = lambda _kind: GameMeta(
        kind="tictactoe_solo",
        name="Tic-Tac-Toe Solo",
        emoji="🤖",
        players=1,
        rated=False,
        wagering=False,
    )
    services.game.live_game = AsyncMock(return_value=live)
    services.game.create_lobby = AsyncMock(return_value=_snapshot())

    interaction = FakeInteraction(user_id=7)
    casts = cast(Any, interaction)
    casts.guild = SimpleNamespace(id=1)
    casts.guild_id = 1
    casts.channel_id = 123
    return interaction


def _solo_game(*, channel_id: int = 123) -> Game:
    now = datetime.now(UTC)
    return Game(
        game_id=uuid4(),
        kind="tictactoe_solo",
        guild_id=1,
        channel_id=channel_id,
        message_id=100,
        host_id=7,
        invitee_id=None,
        capacity=1,
        bet=0,
        status=GameStatus.ACTIVE,
        state={},
        state_version=1,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now,
    )


async def test_hub_play_starts_a_free_solo_game_on_the_message(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    interaction = _tictactoe_solo_hub(cog, fake_ctx, live=None)
    snapshot = _snapshot()
    start = AsyncMock(return_value=snapshot)

    with patch("songbird.cogs.games.start_solo", start), patch("songbird.cogs.games.render", return_value="board"):
        await cog._hub_lobby(as_interaction(interaction), 7, "tictactoe_solo")

    start.assert_awaited_once_with(
        cog.services,
        kind="tictactoe_solo",
        user_id=7,
        guild_id=1,
        channel_id=123,
        message_id=100,
    )
    assert interaction.edit_original[0]["view"] == "board"


async def test_hub_play_reveals_a_new_portau_solo_game(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    interaction = _tictactoe_solo_hub(cog, fake_ctx, live=None)
    snapshot = _snapshot()
    snapshot = snapshot.model_copy(update={"game": snapshot.game.model_copy(update={"kind": "portau_solo"})})
    reveal = AsyncMock(return_value=snapshot)

    with (
        patch("songbird.cogs.games.start_solo", AsyncMock(return_value=snapshot)),
        patch("songbird.cogs.games.animate_portau_start", reveal),
        patch("songbird.cogs.games.render", return_value="board"),
    ):
        await cog._hub_lobby(as_interaction(interaction), 7, "portau_solo")

    reveal.assert_awaited_once_with(
        interaction,
        snapshot,
        cog.services,
        client=cog.bot,
        opening=True,
    )
    assert interaction.edit_original[0]["view"] == "board"


async def test_hub_play_resumes_a_live_solo_game_in_the_same_channel(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    game = _solo_game()
    interaction = _tictactoe_solo_hub(cog, fake_ctx, live=game)
    services = cast(Any, cog.services)
    snapshot = _snapshot()
    services.game.get = AsyncMock(return_value=snapshot)
    services.game.attach_board = AsyncMock(return_value=snapshot)

    with patch("songbird.cogs.games.render", return_value="board"):
        await cog._hub_lobby(as_interaction(interaction), 7, "tictactoe_solo")

    services.game.get.assert_awaited_once_with(game.game_id)
    services.game.attach_board.assert_awaited_once_with(game.game_id, 123, 100)
    services.game.create_lobby.assert_not_awaited()
    assert interaction.edit_original[0]["view"] == "board"


async def test_hub_play_refuses_a_live_solo_game_in_another_channel(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    interaction = _tictactoe_solo_hub(cog, fake_ctx, live=_solo_game(channel_id=999))

    with patch("songbird.cogs.games.start_solo", AsyncMock()):
        await cog._hub_lobby(as_interaction(interaction), 7, "tictactoe_solo")

    assert "<#999>" in interaction.followup.messages[0]["args"][0]
    assert interaction.followup.messages[0]["ephemeral"] is True
    assert interaction.edit_original == []


async def test_transmission_opens_a_private_board(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    services = cast(Any, cog.services)
    services.daily.start = AsyncMock(return_value=DailyStatus(day=datetime.now(UTC).date()))

    await invoke(cog, "transmission", fake_ctx)

    view = ctx.followup.calls[0][1]["view"]
    assert isinstance(view, TransmissionView)
    assert ctx.followup.calls[0][1]["ephemeral"] is True


async def test_howto_opens_the_rules_for_the_named_game(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)

    await invoke(cog, "howto", fake_ctx, game="connect4")

    view = ctx.followup.calls[0][1]["view"]
    assert isinstance(view, HelpView)
    assert view.selected == "connect4"
    assert ctx.followup.calls[0][1]["ephemeral"] is True


async def test_howto_refuses_an_unavailable_game(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)

    await invoke(cog, "howto", fake_ctx, game="othello")

    assert ctx.respond_calls[0]["embed"].description == "That game is not available."


async def test_daily_autocomplete_is_listed_first(cog: GamesCog) -> None:
    from discord.commands import AutocompleteContext

    choices = await cog.game_autocomplete(cast(AutocompleteContext, SimpleNamespace(value="")))

    assert choices[0].value == "transmission"


async def test_daily_leaderboard_uses_the_daily_service(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    services = cast(Any, cog.services)
    services.daily.leaderboard = AsyncMock(
        return_value=[
            DailyLeaderboardRow(
                user_id=7,
                current_streak=4,
                total_solved=9,
                finished_today=None,
            )
        ]
    )

    await invoke(cog, "leaderboard", fake_ctx, game="transmission", scope="Global")

    services.daily.leaderboard.assert_awaited_once_with(user_ids=None, limit=11, offset=0)
    view = ctx.followup.calls[0][1]["view"]
    assert isinstance(view, DailyLeaderboardView)


async def test_daily_channel_can_be_cleared(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx, admin=True)
    services = cast(Any, cog.services)
    services.game.guild_settings = AsyncMock(return_value=SimpleNamespace(enabled=True, daily_channel_id=555))
    services.daily.set_channel = AsyncMock(return_value=SimpleNamespace(enabled=True, daily_channel_id=None))

    await invoke(cog, "settings_command", fake_ctx)

    view = ctx.followup.calls[0][1]["view"]
    select = select_after(view, "Daily transmission")
    interaction = FakeInteraction()

    with patch.object(ChannelSelect, "values", new_callable=PropertyMock, return_value=[]):
        await select.callback(as_interaction(interaction))

    services.daily.set_channel.assert_awaited_once_with(1, None)
    assert interaction.response.defer_calls
    assert interaction.edit_original


async def test_service_errors_are_forwarded(cog: GamesCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _ctx(fake_ctx)
    services = cast(Any, cog.services)
    services.game.meta = lambda _kind: DummyEngine().meta
    services.game.create_lobby = AsyncMock(side_effect=UnknownGame)

    await invoke(cog, "lobby", fake_ctx, game="dummy", bet=0)

    assert ctx.respond_calls[0]["embed"].description == "Unknown game."
