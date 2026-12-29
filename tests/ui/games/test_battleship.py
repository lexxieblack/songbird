"""Battleship board selects, private fire panel, placement view, and rejections."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from discord.ui import ActionRow, Select

from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus, Outcome
from songbird.games.base import NotPlaying, NotYourTurn
from songbird.games.battleship import BattleshipEngine, BattleshipState
from songbird.ui.games.battleship import BattleshipView, FirePanelView, PlacementView, build_view
from songbird.utils import emojis
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, container_of

pytestmark = pytest.mark.discord

ENGINE = BattleshipEngine()


def _state(*, placed: bool = True, due: bool = False) -> BattleshipState:
    state = ENGINE.initial([7, 9], seed="seed", bet=0)
    if placed:
        sides = [side.model_copy(update={"placed": True}) for side in state.sides]
        state = state.model_copy(update={"sides": sides})
    if due:
        state = state.model_copy(update={"place_until": datetime.now(UTC) - timedelta(minutes=1)})
    return state


def _snapshot(
    state: BattleshipState,
    *,
    status: GameStatus = GameStatus.ACTIVE,
    dm: bool = False,
    board_id: int = 100,
) -> GameSnapshot:
    now = datetime.now(UTC)
    game = Game(
        game_id=uuid4(),
        kind="battleship",
        guild_id=None if dm else 1,
        channel_id=None if dm else 1000,
        message_id=None if dm else board_id,
        host_id=7,
        invitee_id=None,
        capacity=2,
        bet=0,
        status=status,
        state=state.model_dump(mode="json"),
        state_version=1,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(hours=1),
    )
    players = [
        GamePlayer(
            game_id=game.game_id,
            user_id=user_id,
            seat=seat,
            outcome=None,
            stake=0,
            rating_before=None,
            rating_after=None,
        )
        for seat, user_id in enumerate((7, 9))
    ]
    return GameSnapshot(game=game, players=players)


def _services(state: BattleshipState, snapshot: GameSnapshot, *, play: Any = None) -> Any:
    return SimpleNamespace(
        game=SimpleNamespace(
            engine=lambda _kind: ENGINE,
            meta=lambda _kind: ENGINE.meta,
            state=lambda _game: state,
            play=play or AsyncMock(return_value=snapshot),
            resign=AsyncMock(return_value=snapshot),
            get=AsyncMock(return_value=snapshot),
        ),
    )


def _board(
    snapshot: GameSnapshot,
    *,
    seat: int | None = None,
    column: int | None = None,
    row: int | None = None,
    play: Any = None,
) -> tuple[BattleshipView, Any]:
    state = ENGINE.state_model.model_validate(snapshot.game.state)
    services = _services(state, snapshot, play=play)
    return BattleshipView(snapshot, cast(Any, services), seat=seat, column=column, row=row), services


def _panel(
    snapshot: GameSnapshot,
    *,
    seat: int = 0,
    column: int | None = None,
    row: int | None = None,
    notice: str | None = None,
    play: Any = None,
) -> tuple[FirePanelView, Any]:
    state = ENGINE.state_model.model_validate(snapshot.game.state)
    services = _services(state, snapshot, play=play)
    view = FirePanelView(snapshot, cast(Any, services), seat=seat, column=column, row=row, notice=notice)
    return view, services


def _placement(snapshot: GameSnapshot, seat: int = 0) -> tuple[PlacementView, Any]:
    state = ENGINE.state_model.model_validate(snapshot.game.state)
    services = _services(state, snapshot)
    return PlacementView(snapshot, cast(Any, services), seat=seat), services


def _selects(view: Any) -> list[Any]:
    return [
        item.children[0]
        for item in container_of(view).items
        if isinstance(item, ActionRow) and isinstance(item.children[0], Select)
    ]


def choose(select: Any, value: str) -> None:
    """Give a select the interaction state a real dispatch would."""
    select._interaction = SimpleNamespace(data={"values": [value]})
    select._selected_values = [value]


async def test_the_guild_board_has_no_selects() -> None:
    snapshot = _snapshot(_state(placed=True))
    view, _ = _board(snapshot)

    assert _selects(view) == []
    assert button_in(view, "Fire").disabled is False


async def test_a_dm_board_has_column_and_row_selects() -> None:
    snapshot = _snapshot(_state(placed=True), dm=True)
    view, _ = _board(snapshot, seat=1)

    selects = _selects(view)

    assert [len(select.options) for select in selects] == [10, 10]
    assert selects[0].custom_id == f"game:{snapshot.game.game_id}:board-column"
    assert selects[1].custom_id == f"game:{snapshot.game.game_id}:board-row"


async def test_choosing_a_column_and_a_row_records_the_cell() -> None:
    snapshot = _snapshot(_state(placed=True), dm=True)
    view, _ = _board(snapshot, seat=1)

    choose(_selects(view)[0], "3")
    column_interaction = FakeInteraction()
    await _selects(view)[0].callback(as_interaction(column_interaction))
    chosen_column = column_interaction.response.edits[0]["view"]
    assert chosen_column.column == 3
    assert chosen_column.row is None
    assert button_in(chosen_column, "Fire").disabled is True

    choose(_selects(chosen_column)[1], "5")
    row_interaction = FakeInteraction()
    await _selects(chosen_column)[1].callback(as_interaction(row_interaction))
    chosen = row_interaction.response.edits[0]["view"]
    assert chosen.column == 3
    assert chosen.row == 5
    assert button_in(chosen, "Fire").disabled is False


async def test_a_dm_fire_plays_the_selected_cell_and_clears_it() -> None:
    snapshot = _snapshot(_state(placed=True), dm=True)
    view, services = _board(snapshot, seat=1, column=2, row=9)

    interaction = FakeInteraction(user_id=9)
    await button_in(view, "Fire").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 9, f"fire:{9 * 10 + 2}")
    assert view.column is None
    assert view.row is None


async def test_a_dm_fire_without_a_coordinate_is_refused() -> None:
    snapshot = _snapshot(_state(placed=True), dm=True)
    view, services = _board(snapshot, seat=1)

    interaction = FakeInteraction(user_id=9)
    await button_in(view, "Fire").callback(as_interaction(interaction))

    assert interaction.response.messages[0]["ephemeral"] is True
    services.game.play.assert_not_awaited()


async def test_a_non_player_is_refused_by_the_service() -> None:
    snapshot = _snapshot(_state(placed=True), dm=True)
    view, services = _board(snapshot, seat=1, column=0, row=0)
    services.game.play = AsyncMock(side_effect=NotPlaying)

    interaction = FakeInteraction(user_id=8)
    await button_in(view, "Fire").callback(as_interaction(interaction))

    assert interaction.followup.messages[0]["ephemeral"] is True
    assert interaction.edit_original == []


async def test_resign_calls_the_service_forfeit() -> None:
    snapshot = _snapshot(_state(placed=True))
    view, services = _board(snapshot)

    interaction = FakeInteraction(user_id=7)
    await button_in(view, "Resign").callback(as_interaction(interaction))

    services.game.resign.assert_awaited_once_with(snapshot.game.game_id, 7)


async def test_the_guild_fire_button_opens_the_private_panel() -> None:
    snapshot = _snapshot(_state(placed=True))
    view, _ = _board(snapshot)

    interaction = FakeInteraction(user_id=9)
    await button_in(view, "Fire").callback(as_interaction(interaction))

    opened = interaction.response.messages[0]
    assert opened["ephemeral"] is True
    assert isinstance(opened["view"], FirePanelView)
    assert opened["view"].seat == 1


async def test_a_stranger_cannot_open_the_panel() -> None:
    snapshot = _snapshot(_state(placed=True))
    view, services = _board(snapshot)

    interaction = FakeInteraction(user_id=8)
    await button_in(view, "Fire").callback(as_interaction(interaction))

    assert interaction.response.messages[0]["ephemeral"] is True
    services.game.get.assert_not_awaited()


async def test_my_fleet_opens_the_players_own_grid_ephemerally() -> None:
    snapshot = _snapshot(_state(placed=True))
    view, _ = _board(snapshot)

    interaction = FakeInteraction(user_id=9)
    await button_in(view, "My fleet").callback(as_interaction(interaction))

    ephemeral = interaction.response.messages[0]
    assert ephemeral["ephemeral"] is True
    assert isinstance(ephemeral["view"], PlacementView)


async def test_the_panel_shows_the_players_fleet() -> None:
    snapshot = _snapshot(_state(placed=True))
    view, _ = _panel(snapshot, seat=1)

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert any("Your fleet" in text for text in contents)


async def test_the_panel_fire_plays_and_edits_itself_in_place() -> None:
    snapshot = _snapshot(_state(placed=True), board_id=999)
    view, services = _panel(snapshot, seat=1, column=2, row=9)

    interaction = FakeInteraction(user_id=9)
    interaction.client = SimpleNamespace(get_channel=lambda _channel_id: object())
    await button_in(view, "Fire").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 9, f"fire:{9 * 10 + 2}")
    assert interaction.followup.messages == []
    edited = interaction.edit_original[0]["view"]
    assert isinstance(edited, FirePanelView)
    assert edited.column is None


async def test_the_panel_fire_without_a_coordinate_edits_a_notice() -> None:
    snapshot = _snapshot(_state(placed=True))
    view, services = _panel(snapshot, seat=1)

    interaction = FakeInteraction(user_id=9)
    await button_in(view, "Fire").callback(as_interaction(interaction))

    services.game.play.assert_not_awaited()
    assert interaction.followup.messages == []
    notice = interaction.response.edits[0]["view"]
    assert isinstance(notice, FirePanelView)
    assert notice.notice == "Pick a column and a row first."


async def test_an_off_turn_panel_fire_edits_the_panel_with_the_error() -> None:
    snapshot = _snapshot(_state(placed=True))
    play = AsyncMock(side_effect=NotYourTurn)
    view, _ = _panel(snapshot, seat=1, column=0, row=0, play=play)

    interaction = FakeInteraction(user_id=9)
    await button_in(view, "Fire").callback(as_interaction(interaction))

    assert interaction.followup.messages == []
    notice = interaction.edit_original[0]["view"]
    assert isinstance(notice, FirePanelView)
    assert notice.notice == "It is not your turn."


async def test_the_panel_close_deletes_itself() -> None:
    snapshot = _snapshot(_state(placed=True))
    view, _ = _panel(snapshot, seat=1)

    interaction = FakeInteraction(user_id=9)
    await button_in(view, "Close").callback(as_interaction(interaction))

    assert interaction.deleted_original is True


async def test_a_panel_can_reuse_the_previous_shot_controls() -> None:
    """The panel is edited in place, so the next turn needs no new ephemeral."""
    snapshot = _snapshot(_state(placed=True))
    view, _ = _panel(snapshot, seat=1, column=0, row=0)

    assert button_in(view, "Fire").disabled is False
    assert all(select.disabled is False for select in _selects(view))


async def test_the_panel_selects_are_disabled_while_placing() -> None:
    snapshot = _snapshot(_state(placed=False))
    view, _ = _panel(snapshot, seat=0)

    assert all(select.disabled for select in _selects(view))
    assert button_in(view, "Fire").disabled is True


async def test_placement_confirm_plays_the_action_and_redraws_the_ephemeral() -> None:
    state = _state(placed=False)
    snapshot = _snapshot(state, dm=True)
    view, services = _placement(snapshot)

    interaction = FakeInteraction(user_id=7)
    await button_in(view, "Confirm").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 7, "confirm")
    assert interaction.edit_original


async def test_placement_shuffle_plays_the_action() -> None:
    state = _state(placed=False)
    snapshot = _snapshot(state, dm=True)
    view, services = _placement(snapshot)

    interaction = FakeInteraction(user_id=7)
    await button_in(view, "Shuffle").callback(as_interaction(interaction))

    services.game.play.assert_awaited_once_with(snapshot.game.game_id, 7, "shuffle")


async def test_placement_auto_places_before_the_action_when_the_window_has_closed() -> None:
    state = _state(placed=False, due=True)
    snapshot = _snapshot(state, dm=True)
    view, services = _placement(snapshot)

    interaction = FakeInteraction(user_id=7)
    await button_in(view, "Confirm").callback(as_interaction(interaction))

    assert services.game.play.await_args_list[0].args == (snapshot.game.game_id, 7, "auto")
    assert services.game.play.await_count == 1


async def test_a_due_dm_board_auto_places_before_firing() -> None:
    state = _state(placed=False, due=True)
    snapshot = _snapshot(state, dm=True)
    view, services = _board(snapshot, seat=0, column=1, row=1)

    interaction = FakeInteraction(user_id=7)
    await button_in(view, "Fire").callback(as_interaction(interaction))

    assert services.game.play.await_args_list[0].args == (snapshot.game.game_id, 7, "auto")
    assert services.game.play.await_args_list[1].args == (snapshot.game.game_id, 7, "fire:11")


async def test_the_board_mentions_who_fires_next() -> None:
    view, _ = _board(_snapshot(_state()))

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert any("<@7> to fire." in content for content in contents)
    assert any(f"{emojis.TURN_ARROW} 🔴 <@7>" in content for content in contents)
    assert any(f"{emojis.BLANK_BLOCK} 🟡 <@9>" in content for content in contents)


async def test_a_finished_game_disables_every_control() -> None:
    snapshot = _snapshot(_state(placed=True), status=GameStatus.FINISHED)
    view, _ = _board(snapshot)

    assert all(button_in(view, label).disabled for label in ("Fire", "My fleet", "Resign"))


async def test_a_resigned_game_says_who_forfeited() -> None:
    snapshot = _snapshot(_state(placed=True), status=GameStatus.FINISHED)
    players = [
        player.model_copy(update={"outcome": Outcome.WIN if player.seat == 0 else Outcome.FORFEIT}) for player in snapshot.players
    ]
    snapshot = snapshot.model_copy(update={"players": players})

    view, _ = _board(snapshot)
    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert "**🏳️ <@9> forfeited.**\n**👑 <@7> wins.**" in contents
    assert "-# Game over." in contents
    assert not any("to fire" in content for content in contents)


async def test_a_dm_seat_board_is_the_placement_view_until_it_confirms() -> None:
    state = _state(placed=False)
    snapshot = _snapshot(state, dm=True)

    view = build_view(snapshot, cast(Any, _services(state, snapshot)), seat=1)
    public = build_view(snapshot, cast(Any, _services(state, snapshot)), seat=None)

    assert isinstance(view, PlacementView)
    assert isinstance(public, BattleshipView)


async def test_a_placed_seat_board_is_the_game_board() -> None:
    state = _state(placed=True)
    snapshot = _snapshot(state, dm=True)

    view = build_view(snapshot, cast(Any, _services(state, snapshot)), seat=1)

    assert isinstance(view, BattleshipView)


async def test_the_public_board_never_renders_a_private_fleet() -> None:
    snapshot = _snapshot(_state(placed=True))
    view, _ = _board(snapshot)

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert not any("Your fleet" in text for text in contents)
    assert any("🔴" in text and "🟡" in text for text in contents)


async def test_a_dm_board_renders_the_players_target_grid() -> None:
    snapshot = _snapshot(_state(placed=True), dm=True)
    state = ENGINE.state_model.model_validate(snapshot.game.state)
    services = _services(state, snapshot)
    view = BattleshipView(snapshot, cast(Any, services), seat=1)

    contents = [item.content for item in container_of(view).items if hasattr(item, "content")]

    assert any("Your target" in text for text in contents)
    assert not any("Your fleet" in text for text in contents)


async def test_each_seat_board_shows_its_own_target() -> None:
    """Restore rebuilds one board per seat; each sees only their own shots."""
    state = ENGINE.act(_state(placed=True), 0, "fire:0")
    snapshot = _snapshot(state, dm=True)
    services = cast(Any, _services(state, snapshot))

    grids = []
    for seat in (0, 1):
        view = BattleshipView(snapshot, services, seat=seat)
        grids.append(next(item.content for item in container_of(view).items if "Your target" in getattr(item, "content", "")))

    assert grids[0] != grids[1]
