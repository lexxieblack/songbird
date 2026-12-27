"""Hub, settings, and lobby component behaviour."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from discord.ui import Section

from songbird.config import GamesSettings
from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus
from songbird.db.models.games.wallet import GameWallet, LedgerEntry
from songbird.games.base import GameMeta
from songbird.games.registry import build_registry
from songbird.ui.games.help import HelpView
from songbird.ui.games.hub import GamesHubView, GamesSettingsView, WalletView
from songbird.ui.games.lobby import LobbyView
from songbird.utils.constants import Text
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, container_of, toggle_in

pytestmark = pytest.mark.discord


def _hub_text(view: GamesHubView) -> str:
    texts: list[str] = []
    for item in container_of(view).items:
        if hasattr(item, "content"):
            texts.append(item.content)
        elif isinstance(item, Section):
            texts.extend(child.content for child in item.items if hasattr(child, "content"))
    return "\n".join(texts)


def _component_count(components: list[dict[str, Any]]) -> int:
    total = 0
    for component in components:
        total += 1 + _component_count(component.get("components", []))
        accessory = component.get("accessory")
        if isinstance(accessory, dict):
            total += _component_count([accessory])
    return total


WALLET = GameWallet(
    user_id=7,
    balance=500,
    lifetime_earned=25,
    last_claim_on=None,
    updated_at=datetime.now(UTC),
)


def _ledger() -> list[LedgerEntry]:
    return [
        LedgerEntry(
            entry_id=uuid4(),
            user_id=7,
            delta=500,
            reason="starting_grant",
            game_id=None,
            balance_after=500,
            created_at=datetime.now(UTC),
        )
    ]


async def test_hub_renders_balance_and_claim_button() -> None:
    on_claim = AsyncMock()
    view = GamesHubView(WALLET, _ledger(), [], on_wallet=AsyncMock(), on_claim=on_claim, author_id=7)

    await button_in(view, "Claim").callback(as_interaction(FakeInteraction()))

    on_claim.assert_awaited_once()


async def test_hub_greys_out_the_claim_button_when_claimed() -> None:
    view = GamesHubView(
        WALLET,
        [],
        [],
        on_wallet=AsyncMock(),
        on_claim=AsyncMock(),
        author_id=7,
        claim_available=False,
    )

    button = button_in(view, "Claimed")
    assert button.disabled is True


async def test_wallet_greys_out_the_claim_button_when_claimed() -> None:
    view = WalletView(
        WALLET,
        [],
        on_claim=AsyncMock(),
        author_id=7,
        claim_available=False,
    )

    assert button_in(view, "Claimed").disabled is True


async def test_wallet_renders_recent_transactions_and_back() -> None:
    on_back = AsyncMock()
    view = WalletView(WALLET, _ledger(), on_claim=AsyncMock(), on_back=on_back, author_id=7)

    await button_in(view, "Back").callback(as_interaction(FakeInteraction()))

    on_back.assert_awaited_once()


async def test_settings_toggle_sends_the_opposite_value() -> None:
    on_toggle = AsyncMock()
    view = GamesSettingsView(True, on_toggle=on_toggle, author_id=7)

    await toggle_in(view, "Games enabled").callback(as_interaction(FakeInteraction()))

    on_toggle.assert_awaited_once()
    call = on_toggle.await_args
    assert call is not None
    assert call.args[1] is False


async def test_hub_fits_discords_component_cap_with_every_game() -> None:
    metas = [engine.meta for engine in build_registry(GamesSettings()).values()]
    view = GamesHubView(
        WALLET,
        _ledger(),
        metas,
        on_wallet=AsyncMock(),
        on_claim=AsyncMock(),
        on_daily=AsyncMock(),
        on_play=AsyncMock(),
        on_how=AsyncMock(),
        on_page=AsyncMock(),
        author_id=7,
        daily_available=True,
    )

    assert _component_count(view.to_components()) <= 40


async def test_hub_paginates_games_and_stays_under_the_component_cap() -> None:
    metas = [GameMeta(kind=f"game{index}", name=f"Game {index}", emoji="🧪") for index in range(20)]
    on_page = AsyncMock()
    pages = [
        GamesHubView(
            WALLET,
            _ledger(),
            metas,
            on_wallet=AsyncMock(),
            on_claim=AsyncMock(),
            on_daily=AsyncMock(),
            on_play=AsyncMock(),
            on_how=AsyncMock(),
            on_page=on_page,
            author_id=7,
            daily_available=True,
            page=page,
        )
        for page in range(3)
    ]

    assert all(_component_count(view.to_components()) <= 40 for view in pages)
    first = _hub_text(pages[0])
    last = _hub_text(pages[2])
    assert "Page 1 of 3" in first and "Game 0" in first and "Game 8" not in first
    assert "Page 3 of 3" in last and "Game 19" in last and "Game 0" not in last
    assert button_in(pages[0], "Previous").disabled is True
    assert button_in(pages[0], "Next").disabled is False
    assert button_in(pages[2], "Previous").disabled is False
    assert button_in(pages[2], "Next").disabled is True

    interaction = FakeInteraction()
    await button_in(pages[0], "Next").callback(as_interaction(interaction))
    on_page.assert_awaited_once()
    call = on_page.await_args
    assert call is not None
    assert call.args[0] is interaction and call.args[1] == 1


async def test_hub_clamps_an_out_of_range_page() -> None:
    metas = [GameMeta(kind=f"game{index}", name=f"Game {index}", emoji="🧪") for index in range(20)]
    view = GamesHubView(
        WALLET,
        _ledger(),
        metas,
        on_wallet=AsyncMock(),
        on_claim=AsyncMock(),
        on_page=AsyncMock(),
        author_id=7,
        page=99,
    )

    assert "Page 3 of 3" in _hub_text(view)
    assert button_in(view, "Next").disabled is True


async def test_hub_play_button_starts_the_game_kind() -> None:
    on_play = AsyncMock()
    view = GamesHubView(
        WALLET,
        [],
        [GameMeta(kind="connect4", name="Connect 4", emoji="🔴")],
        on_wallet=AsyncMock(),
        on_claim=AsyncMock(),
        on_play=on_play,
        author_id=7,
    )

    await button_in(view, "Play").callback(as_interaction(FakeInteraction()))

    on_play.assert_awaited_once()
    call = on_play.await_args
    assert call is not None
    assert call.args[1] == "connect4"


async def test_hub_gives_a_solo_game_a_play_button() -> None:
    on_play = AsyncMock()
    view = GamesHubView(
        WALLET,
        [],
        [GameMeta(kind="blackjack", name="Blackjack", emoji="🃏", players=1, rated=False, wagering=False, house=True)],
        on_wallet=AsyncMock(),
        on_claim=AsyncMock(),
        on_play=on_play,
        author_id=7,
    )

    await button_in(view, "Play").callback(as_interaction(FakeInteraction()))

    on_play.assert_awaited_once()
    call = on_play.await_args
    assert call is not None
    assert call.args[1] == "blackjack"


def _snapshot() -> GameSnapshot:
    now = datetime.now(UTC)
    game = Game(
        game_id=uuid4(),
        kind="dummy",
        guild_id=1,
        channel_id=1000,
        message_id=100,
        host_id=1,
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
    players = [
        GamePlayer(
            game_id=game.game_id,
            user_id=1,
            seat=0,
            outcome=None,
            stake=50,
            rating_before=None,
            rating_after=None,
        )
    ]
    return GameSnapshot(game=game, players=players)


def _services(snapshot: GameSnapshot) -> Any:
    return SimpleNamespace(
        game=SimpleNamespace(
            meta=lambda kind: GameMeta(kind=kind, name="Dummy", emoji="🧪"),
            enabled_metas=lambda: [GameMeta(kind="dummy", name="Dummy", emoji="🧪")],
            join=AsyncMock(return_value=snapshot),
            leave=AsyncMock(return_value=snapshot),
            kick=AsyncMock(return_value=snapshot),
            start=AsyncMock(return_value=snapshot),
        )
    )


def _lobby(snapshot: GameSnapshot) -> tuple[LobbyView, Any]:
    services = _services(snapshot)
    view = LobbyView(snapshot, cast(Any, services))
    return view, services


def _full_lobby() -> GameSnapshot:
    snapshot = _snapshot()
    joiner = GamePlayer(
        game_id=snapshot.game.game_id,
        user_id=2,
        seat=1,
        outcome=None,
        stake=50,
        rating_before=None,
        rating_after=None,
    )
    return snapshot.model_copy(update={"players": [*snapshot.players, joiner]})


async def test_host_can_kick_the_other_seat() -> None:
    snapshot = _full_lobby()
    view, services = _lobby(snapshot)
    assert view.is_persistent()

    interaction = FakeInteraction(user_id=1)
    await button_in(view, "Kick").callback(as_interaction(interaction))

    services.game.kick.assert_awaited_once_with(snapshot.game.game_id, 1, 2)
    assert interaction.response.defer_calls


async def test_a_guest_cannot_kick() -> None:
    snapshot = _full_lobby()
    view, services = _lobby(snapshot)

    await button_in(view, "Kick").callback(as_interaction(FakeInteraction(user_id=2)))

    services.game.kick.assert_not_awaited()


async def test_lobby_view_is_persistent() -> None:
    view, _ = _lobby(_snapshot())

    assert view.timeout is None
    assert view.is_persistent()


async def test_a_lobby_shows_every_seat_including_empty_ones() -> None:
    view, _ = _lobby(_snapshot())
    contents = "\n".join(item.content for item in container_of(view).items if hasattr(item, "content"))

    assert "`1.` <@1> · host" in contents
    assert "`2.` *empty*" in contents


async def test_lobby_buttons_resolve_the_game_and_call_the_service() -> None:
    snapshot = _snapshot()
    view, services = _lobby(snapshot)

    join = button_in(view, "Join")
    assert join.custom_id == f"game:{snapshot.game.game_id}:join"

    interaction = FakeInteraction()
    await join.callback(as_interaction(interaction))

    services.game.join.assert_awaited_once_with(snapshot.game.game_id, 7)
    assert interaction.response.defer_calls


async def test_lobby_how_button_opens_the_rules_ephemerally() -> None:
    view, _ = _lobby(_snapshot())

    interaction = FakeInteraction()
    await button_in(view, "How").callback(as_interaction(interaction))

    sent = interaction.response.messages[0]
    assert isinstance(sent["view"], HelpView)
    assert sent["ephemeral"] is True


async def test_lobby_surfaces_a_rejected_action_ephemerally() -> None:
    from songbird.games.base import NotPlaying

    snapshot = _snapshot()
    view, services = _lobby(snapshot)
    services.game.join = AsyncMock(side_effect=NotPlaying)

    interaction = FakeInteraction()
    await button_in(view, "Join").callback(as_interaction(interaction))

    assert interaction.followup.messages[0]["ephemeral"] is True
    assert interaction.edit_original == []


async def test_closed_lobby_is_dismissable_by_the_canceller() -> None:
    snapshot = _snapshot()
    closed = snapshot.model_copy(update={"game": snapshot.game.model_copy(update={"status": GameStatus.ABANDONED})})
    view, services = _lobby(snapshot)
    services.game.leave = AsyncMock(return_value=closed)

    canceller = FakeInteraction(user_id=7)
    await button_in(view, "Cancel").callback(as_interaction(canceller))

    closed_view = canceller.edit_original[-1]["view"]
    close = button_in(closed_view, Text.EMOJI_X)

    owner = FakeInteraction(user_id=7)
    await close.callback(as_interaction(owner))

    assert owner.deleted_message is True
    assert owner.response.messages == []


async def test_a_closed_lobby_delete_button_refuses_other_users() -> None:
    snapshot = _snapshot()
    closed = snapshot.model_copy(update={"game": snapshot.game.model_copy(update={"status": GameStatus.ABANDONED})})
    view, services = _lobby(snapshot)
    services.game.leave = AsyncMock(return_value=closed)

    canceller = FakeInteraction(user_id=7)
    await button_in(view, "Cancel").callback(as_interaction(canceller))

    close = button_in(canceller.edit_original[-1]["view"], Text.EMOJI_X)
    stranger = FakeInteraction(user_id=8)
    await close.callback(as_interaction(stranger))

    assert stranger.deleted_message is False
    assert stranger.response.messages[0]["ephemeral"] is True
