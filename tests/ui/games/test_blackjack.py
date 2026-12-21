"""Blackjack bet panel, hole-card hiding, and button wiring."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Literal, cast
from unittest.mock import AsyncMock, PropertyMock, patch
from uuid import uuid4

import pytest
from discord.ui import ActionRow, Select, TextDisplay

from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus
from songbird.db.models.games.wallet import GameWallet
from songbird.games.base import InsufficientFunds
from songbird.games.blackjack import BlackjackEngine, BlackjackState
from songbird.ui.games.blackjack import BetView, BlackjackView, _BetSelect
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, container_of

pytestmark = pytest.mark.discord

ENGINE = BlackjackEngine()
Phase = Literal["player", "dealer", "done"]


def _state(
    player: list[str],
    dealer: list[str],
    *,
    bet: int = 100,
    phase: Phase = "player",
    doubled: bool = False,
) -> BlackjackState:
    return BlackjackState(
        shoe=["2C"] * 60,
        shoe_index=0,
        player=player,
        dealer=dealer,
        bet=bet,
        phase=phase,
        doubled=doubled,
        seed="seed",
    )


def _wallet(balance: int = 500) -> GameWallet:
    return GameWallet(
        user_id=7,
        balance=balance,
        lifetime_earned=0,
        last_claim_on=None,
        updated_at=datetime.now(UTC),
    )


def _snapshot(state: BlackjackState, *, status: GameStatus = GameStatus.ACTIVE, stake: int = 100) -> GameSnapshot:
    now = datetime.now(UTC)
    game = Game(
        game_id=uuid4(),
        kind="blackjack",
        guild_id=1,
        channel_id=None,
        message_id=None,
        host_id=7,
        invitee_id=None,
        capacity=1,
        bet=100,
        status=status,
        state=state.model_dump(mode="json"),
        state_version=1,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(minutes=10),
    )
    players = [
        GamePlayer(
            game_id=game.game_id,
            user_id=7,
            seat=0,
            outcome=None,
            stake=stake,
            rating_before=None,
            rating_after=None,
        )
    ]
    return GameSnapshot(game=game, players=players)


def _services(state: BlackjackState, snapshot: GameSnapshot, *, balance: int = 500) -> Any:
    return SimpleNamespace(
        game=SimpleNamespace(
            engine=lambda _kind: ENGINE,
            meta=lambda _kind: ENGINE.meta,
            state=lambda _game: state,
            play=AsyncMock(return_value=snapshot),
            get=AsyncMock(return_value=snapshot),
            create_lobby=AsyncMock(return_value=snapshot),
            start=AsyncMock(return_value=snapshot),
            leave=AsyncMock(return_value=snapshot),
        ),
        wallet=SimpleNamespace(get=AsyncMock(return_value=_wallet(balance))),
    )


def _hand(snapshot: GameSnapshot, state: BlackjackState, *, balance: int = 500) -> tuple[BlackjackView, Any]:
    services = _services(state, snapshot, balance=balance)
    return BlackjackView(snapshot, cast(Any, services), balance=balance), services


def _contents(view: object) -> list[str]:
    return [item.content for item in container_of(view).items if isinstance(item, TextDisplay)]


def _select(view: object) -> Any:
    for item in container_of(view).items:
        if isinstance(item, ActionRow) and isinstance(item.children[0], Select):
            return item.children[0]
    raise AssertionError("no select in the bet panel")


async def test_the_bet_panel_caps_its_presets_at_the_balance() -> None:
    view = BetView(
        cast(Any, _services(_state(["10S", "8H"], ["10D", "7C"]), _snapshot(_state(["10S"], ["10D"])))),
        _wallet(60),
        user_id=7,
        guild_id=1,
    )

    select = _select(view)
    assert [option.value for option in select.options] == ["10", "25", "50"]
    assert view.amount == 10
    assert button_in(view, "Deal").disabled is False


async def test_the_bet_panel_hides_the_select_when_the_balance_is_too_low() -> None:
    view = BetView(
        cast(Any, _services(_state(["10S", "8H"], ["10D", "7C"]), _snapshot(_state(["10S"], ["10D"])))),
        _wallet(5),
        user_id=7,
        guild_id=1,
    )

    assert not any(isinstance(item, ActionRow) and isinstance(item.children[0], Select) for item in container_of(view).items)
    assert any("Not enough eddies" in content for content in _contents(view))


async def test_picking_an_amount_redraws_the_bet_panel() -> None:
    view = BetView(
        cast(Any, _services(_state(["10S", "8H"], ["10D", "7C"]), _snapshot(_state(["10S"], ["10D"])))),
        _wallet(500),
        user_id=7,
        guild_id=1,
    )
    select = _select(view)
    interaction = FakeInteraction(user_id=7)

    with patch.object(_BetSelect, "values", new_callable=PropertyMock, return_value=["50"]):
        await select.callback(as_interaction(interaction))

    assert interaction.response.defer_calls
    assert interaction.edit_original
    assert interaction.edit_original[0]["view"].amount == 50
    assert button_in(interaction.edit_original[0]["view"], "Deal").custom_id == "blackjack:deal"


async def test_a_double_deal_is_acknowledged_and_ignored() -> None:
    state = _state(["10S", "8H"], ["10D", "7C"])
    snapshot = _snapshot(state)
    services = _services(state, snapshot)
    view = BetView(cast(Any, services), _wallet(500), user_id=7, guild_id=1)
    view._busy = True
    interaction = FakeInteraction(user_id=7)

    await button_in(view, "Deal").callback(as_interaction(interaction))

    services.game.create_lobby.assert_not_awaited()
    assert interaction.response.defer_calls


async def test_dealing_creates_starts_and_edits_the_same_message() -> None:
    state = _state(["10S", "8H"], ["10D", "7C"])
    snapshot = _snapshot(state)
    services = _services(state, snapshot)
    view = BetView(cast(Any, services), _wallet(500), user_id=7, guild_id=1)
    interaction = FakeInteraction(user_id=7)

    with patch("songbird.ui.games.blackjack.sleep", new_callable=AsyncMock):
        await button_in(view, "Deal").callback(as_interaction(interaction))

    services.game.create_lobby.assert_awaited_once_with("blackjack", 7, 1, None, stake=10)
    services.game.start.assert_awaited_once_with(snapshot.game.game_id, 7)
    views = [call["view"] for call in interaction.edit_original]
    assert len(views) == 5
    assert all(isinstance(candidate, BlackjackView) for candidate in views)
    assert views[0].dealing is True
    assert views[-1].dealing is False


async def test_the_opening_deal_reveals_one_card_at_a_time_in_deal_order() -> None:
    state = _state(["10S", "8H"], ["10D", "7C"])
    services = _services(state, _snapshot(state))
    view = BetView(cast(Any, services), _wallet(500), user_id=7, guild_id=1)
    interaction = FakeInteraction(user_id=7)

    with patch("songbird.ui.games.blackjack.sleep", new_callable=AsyncMock) as sleep:
        await button_in(view, "Deal").callback(as_interaction(interaction))

    views = [call["view"] for call in interaction.edit_original]
    reveals = [
        (candidate.reveal.player, candidate.reveal.dealer, candidate.reveal.hole, candidate.reveal.animated) for candidate in views
    ]

    assert reveals == [
        (1, 0, False, ("player", 0)),
        (1, 1, False, ("dealer", 0)),
        (2, 1, False, ("player", 1)),
        (2, 1, True, None),
        (2, 1, True, None),
    ]
    assert [candidate.dealing for candidate in views] == [True, True, True, True, False]
    assert sleep.await_count == 4


async def test_a_natural_on_the_deal_reveals_the_hole_before_the_result() -> None:
    state = _state(["AS", "KH"], ["9D", "7C"], phase="done")
    services = _services(state, _snapshot(state, status=GameStatus.FINISHED))
    view = BetView(cast(Any, services), _wallet(500), user_id=7, guild_id=1)
    interaction = FakeInteraction(user_id=7)

    with patch("songbird.ui.games.blackjack.sleep", new_callable=AsyncMock):
        await button_in(view, "Deal").callback(as_interaction(interaction))

    views = [call["view"] for call in interaction.edit_original]
    reveals = [
        (candidate.reveal.player, candidate.reveal.dealer, candidate.reveal.hole, candidate.reveal.animated) for candidate in views
    ]

    assert reveals[-2] == (2, 2, False, ("dealer", 1))
    assert reveals[-1] == (2, 2, False, None)
    assert "Blackjack! You win." in "\n".join(_contents(views[-1]))


async def test_standing_reveals_the_hole_then_each_dealer_draw() -> None:
    old = _state(["10S", "8H"], ["6D", "10C"])
    new = old.model_copy(update={"phase": "done", "dealer": ["6D", "10C", "5S"]})
    snapshot = _snapshot(new, status=GameStatus.FINISHED)
    view, services = _hand(snapshot, old)
    services.game.state = lambda _game: new
    interaction = FakeInteraction(user_id=7)

    with patch("songbird.ui.games.blackjack.sleep", new_callable=AsyncMock) as sleep:
        await button_in(view, "Stand").callback(as_interaction(interaction))

    views = [call["view"] for call in interaction.edit_original]
    reveals = [
        (candidate.reveal.player, candidate.reveal.dealer, candidate.reveal.hole, candidate.reveal.animated) for candidate in views
    ]

    assert reveals == [
        (2, 2, False, ("dealer", 1)),
        (2, 3, False, ("dealer", 2)),
        (2, 3, False, None),
    ]
    assert sleep.await_count == 2


async def test_a_hit_reveals_only_the_new_player_card_and_keeps_the_hand_open() -> None:
    old = _state(["10S", "2H"], ["5D", "6C"])
    new = old.model_copy(update={"player": ["10S", "2H", "3D"]})
    snapshot = _snapshot(new)
    view, services = _hand(snapshot, old)
    services.game.state = lambda _game: new
    interaction = FakeInteraction(user_id=7)

    with patch("songbird.ui.games.blackjack.sleep", new_callable=AsyncMock) as sleep:
        await button_in(view, "Hit").callback(as_interaction(interaction))

    views = [call["view"] for call in interaction.edit_original]
    reveals = [
        (candidate.reveal.player, candidate.reveal.dealer, candidate.reveal.hole, candidate.reveal.animated) for candidate in views
    ]

    assert reveals == [
        (3, 1, True, ("player", 2)),
        (3, 1, True, None),
    ]
    assert sleep.await_count == 1
    assert button_in(views[-1], "Hit").disabled is False


async def test_a_bust_reveals_the_player_card_then_the_hole_before_the_result() -> None:
    old = _state(["10S", "6H"], ["5D", "6C"])
    new = old.model_copy(update={"phase": "done", "player": ["10S", "6H", "10D"]})
    snapshot = _snapshot(new, status=GameStatus.FINISHED)
    view, services = _hand(snapshot, old)
    services.game.state = lambda _game: new
    interaction = FakeInteraction(user_id=7)

    with patch("songbird.ui.games.blackjack.sleep", new_callable=AsyncMock) as sleep:
        await button_in(view, "Hit").callback(as_interaction(interaction))

    views = [call["view"] for call in interaction.edit_original]
    reveals = [
        (candidate.reveal.player, candidate.reveal.dealer, candidate.reveal.hole, candidate.reveal.animated) for candidate in views
    ]

    assert reveals == [
        (3, 1, True, ("player", 2)),
        (3, 2, False, ("dealer", 1)),
        (3, 2, False, None),
    ]
    assert sleep.await_count == 2


async def test_a_failed_deal_shows_the_error_without_editing_the_panel() -> None:
    state = _state(["10S", "8H"], ["10D", "7C"])
    snapshot = _snapshot(state)
    services = _services(state, snapshot)
    services.game.create_lobby = AsyncMock(side_effect=InsufficientFunds)
    view = BetView(cast(Any, services), _wallet(500), user_id=7, guild_id=1)
    interaction = FakeInteraction(user_id=7)

    await button_in(view, "Deal").callback(as_interaction(interaction))

    assert interaction.followup.messages[0]["ephemeral"] is True
    assert isinstance(interaction.edit_original[0]["view"], BetView)


async def test_the_hole_card_is_hidden_while_the_player_acts() -> None:
    state = _state(["10S", "8H"], ["5D", "6C"])
    view, _ = _hand(_snapshot(state), state)

    text = "\n".join(_contents(view))

    assert "card_back_static" in text
    assert "card_6_static" not in text
    assert "Your hand." in text


async def test_a_finished_hand_reveals_the_dealer_and_disables_every_button() -> None:
    state = _state(["10S", "8H"], ["5D", "6C"], phase="done")
    view, _ = _hand(_snapshot(state, status=GameStatus.FINISHED), state)

    assert all(button_in(view, label).disabled for label in ("Hit", "Stand", "Double", "Leave"))
    text = "\n".join(_contents(view))
    assert "card_back_static" not in text
    assert "card_6_static" in text


async def test_a_push_says_the_stake_is_returned() -> None:
    state = _state(["KS", "5D", "2H"], ["2C", "QS", "5C"], phase="done")
    view, _ = _hand(_snapshot(state, status=GameStatus.FINISHED), state)

    text = "\n".join(_contents(view))

    assert "🤝 It is a draw. 100 eddies returned." in text


async def test_a_win_and_a_loss_name_the_outcome_and_the_amount() -> None:
    win = _state(["10S", "8H"], ["10D", "7C"], phase="done")
    loss = _state(["10S", "6H"], ["10D", "7C"], phase="done")

    won, _ = _hand(_snapshot(win, status=GameStatus.FINISHED), win)
    lost, _ = _hand(_snapshot(loss, status=GameStatus.FINISHED), loss)

    assert "👑 You win. +100 eddies." in "\n".join(_contents(won))
    assert "🏳️ You lose. 100 eddies lost." in "\n".join(_contents(lost))


async def test_double_is_disabled_when_the_balance_cannot_cover_it() -> None:
    state = _state(["10S", "2H"], ["5D", "6C"])
    view, _ = _hand(_snapshot(state), state, balance=50)

    assert button_in(view, "Double").disabled is True


async def test_double_is_enabled_on_the_first_two_cards_when_the_balance_covers_it() -> None:
    state = _state(["10S", "2H"], ["5D", "6C"])
    view, _ = _hand(_snapshot(state), state, balance=500)

    assert button_in(view, "Double").disabled is False


async def test_hit_plays_the_action_and_edits_the_same_message() -> None:
    state = _state(["10S", "2H"], ["5D", "6C"])
    snapshot = _snapshot(state)
    view, services = _hand(snapshot, state)
    interaction = FakeInteraction(user_id=7)

    await button_in(view, "Hit").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 7, "hit")
    assert interaction.edit_original


async def test_leave_plays_a_stand() -> None:
    state = _state(["10S", "2H"], ["5D", "6C"])
    snapshot = _snapshot(state)
    view, services = _hand(snapshot, state)
    interaction = FakeInteraction(user_id=7)

    await button_in(view, "Leave").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 7, "stand")


async def test_double_plays_the_action() -> None:
    state = _state(["10S", "2H"], ["5D", "6C"])
    snapshot = _snapshot(state)
    view, services = _hand(snapshot, state)
    interaction = FakeInteraction(user_id=7)

    await button_in(view, "Double").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 7, "double")


async def test_a_rejected_action_shows_an_ephemeral_without_editing() -> None:
    state = _state(["10S", "2H"], ["5D", "6C"])
    snapshot = _snapshot(state)
    view, services = _hand(snapshot, state)
    services.game.play = AsyncMock(side_effect=InsufficientFunds)
    interaction = FakeInteraction(user_id=7)

    await button_in(view, "Double").callback(as_interaction(interaction))

    assert interaction.followup.messages[0]["ephemeral"] is True
    assert interaction.edit_original == []


async def test_the_hand_is_persistent_so_a_restart_can_restore_it() -> None:
    state = _state(["10S", "2H"], ["5D", "6C"])
    view, _ = _hand(_snapshot(state), state)

    assert view.is_persistent() is True


async def test_every_button_carries_the_game_id() -> None:
    state = _state(["10S", "2H"], ["5D", "6C"])
    snapshot = _snapshot(state)
    view, _ = _hand(snapshot, state)

    assert button_in(view, "Hit").custom_id == f"game:{snapshot.game.game_id}:hit"
    assert button_in(view, "Leave").custom_id == f"game:{snapshot.game.game_id}:leave"


async def test_the_hand_shows_the_escrowed_stake() -> None:
    state = _state(["10S", "2H"], ["5D", "6C"])
    snapshot = _snapshot(state, stake=200)
    view, _ = _hand(snapshot, state)

    assert any("Stake: 200" in content for content in _contents(view))
