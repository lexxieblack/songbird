"""Portau board, ephemeral hand panel, avatars, and replay."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Literal, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import discord
import pytest
from discord.ui import ActionRow, Button, Section

from songbird.db.models.games.game import Game, GamePlayer, GameSnapshot, GameStatus, Outcome
from songbird.games.base import StaleMove
from songbird.games.portau import (
    HAND_SIZE,
    JOKER,
    MAX_TRADES,
    RANKS,
    SLOTS,
    PortauEngine,
    PortauPlayer,
    PortauState,
    SoloPortauEngine,
)
from songbird.ui.games.portau import (
    CARD_DELAY,
    PortauHandView,
    PortauView,
    _animate_action,
    animate_portau_start,
    build_view,
)
from songbird.utils import emojis
from tests.ui.fakes import FakeInteraction, as_interaction, container_of

pytestmark = pytest.mark.discord


@pytest.fixture(autouse=True)
def _mock_reveal_sleep(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    sleep = AsyncMock()
    monkeypatch.setattr("songbird.ui.games.portau.sleep", sleep)
    return sleep


VERSUS = PortauEngine()
SOLO = SoloPortauEngine()


class _Message:
    def __init__(self, message_id: int = 200) -> None:
        self.id = message_id
        self.edits: list[dict[str, Any]] = []

    async def edit(self, **kwargs: Any) -> None:
        self.edits.append(kwargs)


class _Channel(discord.abc.Messageable):
    def __init__(self, message: _Message) -> None:
        self.message = message

    async def _get_channel(self) -> Any:
        return self

    async def fetch_message(self, message_id: int) -> Any:
        assert message_id == self.message.id
        return self.message


class _Client:
    def __init__(self) -> None:
        self.users: dict[int, Any] = {}
        self.user: Any = None
        self.message = _Message()
        self.channel = _Channel(self.message)

    def get_user(self, user_id: int) -> Any:
        return self.users.get(user_id)

    def get_channel(self, _channel_id: int) -> _Channel:
        return self.channel


def _board(*cards: tuple[int, str]) -> list[str | None]:
    board: list[str | None] = [None] * SLOTS
    for slot, card in cards:
        board[slot] = card
    return board


def _state(
    *,
    board: list[str | None] | None = None,
    hands: list[list[str]] | None = None,
    fresh: list[list[bool]] | None = None,
    scores: tuple[int, int] = (0, 0),
    trades: tuple[int, int] = (MAX_TRADES, MAX_TRADES),
    turn: Literal[0, 1] = 0,
    deck: list[str] | None = None,
) -> PortauState:
    board = board if board is not None else _board((0, "AS"), (12, "KS"))
    hands = hands if hands is not None else [["2S", "7S", "5S", "9S"], ["3S", "6S", "8S", "10S"]]
    fresh = fresh if fresh is not None else [[False] * len(hand) for hand in hands]
    players = [
        PortauPlayer(hand=hands[index], fresh=fresh[index], score=scores[index], trades_left=trades[index]) for index in range(2)
    ]
    return PortauState(
        deck=deck if deck is not None else ["4S", "5S", "6S", "7S", "8S", "9S"],
        board=board,
        players=players,
        turn=turn,
        seed="seed",
    )


def _snapshot(
    state: PortauState,
    *,
    kind: str = "portau",
    status: GameStatus = GameStatus.ACTIVE,
    bet: int = 100,
    message_id: int = 200,
    channel_id: int = 1000,
    guild_id: int | None = 1,
) -> GameSnapshot:
    now = datetime.now(UTC)
    solo = kind == "portau_solo"
    game = Game(
        game_id=uuid4(),
        kind=kind,
        guild_id=guild_id,
        channel_id=channel_id,
        message_id=message_id,
        host_id=7,
        invitee_id=None,
        capacity=1 if solo else 2,
        bet=0 if solo else bet,
        status=status,
        state=state.model_dump(mode="json"),
        state_version=1,
        schema_version=1,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(minutes=30),
    )
    seats = (7,) if solo else (7, 9)
    players = [
        GamePlayer(
            game_id=game.game_id,
            user_id=user_id,
            seat=seat,
            outcome=None,
            stake=0 if solo else bet,
            rating_before=None,
            rating_after=None,
        )
        for seat, user_id in enumerate(seats)
    ]
    return GameSnapshot(game=game, players=players)


def _services(
    state: PortauState,
    snapshot: GameSnapshot,
    *,
    play: Any = None,
    resign: Any = None,
    get: Any = None,
) -> Any:
    engine = SOLO if snapshot.game.kind == "portau_solo" else VERSUS
    return SimpleNamespace(
        game=SimpleNamespace(
            engine=lambda _kind: engine,
            meta=lambda _kind: engine.meta,
            state=lambda _game: state,
            play=play or AsyncMock(return_value=snapshot),
            resign=resign or AsyncMock(return_value=snapshot),
            get=get or AsyncMock(return_value=snapshot),
            create_lobby=AsyncMock(return_value=snapshot),
            start=AsyncMock(return_value=snapshot),
            leave=AsyncMock(return_value=snapshot),
            attach_board=AsyncMock(return_value=snapshot),
        ),
    )


def _client_with_users() -> _Client:
    client = _Client()
    client.user = SimpleNamespace(display_avatar=SimpleNamespace(url="https://example.test/bot.png"))
    client.users = {
        7: SimpleNamespace(display_avatar=SimpleNamespace(url="https://example.test/7.png")),
        9: SimpleNamespace(display_avatar=SimpleNamespace(url="https://example.test/9.png")),
    }
    return client


def _buttons(view: object) -> list[Button[Any]]:
    buttons: list[Button[Any]] = []
    for item in container_of(view).items:
        if isinstance(item, ActionRow):
            buttons.extend(child for child in item.children if isinstance(child, Button))
    return buttons


def _button(view: object, suffix: str) -> Button[Any]:
    for button in _buttons(view):
        if (button.custom_id or "").endswith(suffix):
            return button
    raise AssertionError(f"No button ending in {suffix!r}")


def _texts(view: object) -> list[str]:
    texts: list[str] = []
    for item in container_of(view).items:
        if hasattr(item, "content"):
            texts.append(item.content)
        elif isinstance(item, Section):
            texts.extend(child.content for child in item.items if hasattr(child, "content"))
    return texts


async def test_board_shows_both_hands_avatars_scores_and_highlights() -> None:
    state = _state(board=_board((0, "AS"), (12, "KS")), scores=(12, 9))
    snapshot = _snapshot(state)
    client = _client_with_users()
    view = PortauView(snapshot, _services(state, snapshot), client=cast(Any, client))

    sections = [item for item in container_of(view).items if isinstance(item, Section)]
    assert len(sections) == 2
    assert [getattr(section.accessory, "url", None) for section in sections] == [
        "https://example.test/7.png",
        "https://example.test/9.png",
    ]
    text = "\n".join(_texts(view))
    assert "<@7>" in text and "<@9>" in text
    assert f"{emojis.TURN_ARROW} **<@7>**" in text
    assert f"{emojis.BLANK_BLOCK} **<@9>**" in text
    assert "**12 pts**" in text and "**9 pts**" in text
    assert "# 🇦 2️⃣ 3️⃣ 4️⃣ 5️⃣ 6️⃣ 7️⃣ 8️⃣ 9️⃣ 🔟 🇯 🇶 🇰" in text
    assert str(emojis.PORTAU_SLOT_7) in text
    assert str(emojis.PORTAU_SLOT_4) in text
    assert f"7{emojis.PORTAU_SLOT_7}" not in text
    assert "Pot: 200 eddies" in text
    assert "\n# " in text
    assert _button(view, "open_hand").label == "Open hand"
    assert _button(view, "resign").label == "Resign"


async def test_solo_board_uses_a_bot_hand_and_no_resign() -> None:
    state = _state(turn=0)
    snapshot = _snapshot(state, kind="portau_solo")
    view = PortauView(snapshot, _services(state, snapshot), client=cast(Any, _client_with_users()))

    sections = [item for item in container_of(view).items if isinstance(item, Section)]
    assert len(sections) == 2
    assert getattr(sections[1].accessory, "url", None) == "https://example.test/bot.png"
    text = "\n".join(_texts(view))
    assert "🤖 Bot" in text
    assert "Free practice" in text
    assert _button(view, "hand:play:0").disabled is False
    assert _button(view, "hand:trade:0").disabled is True
    with pytest.raises(AssertionError):
        _button(view, "open_hand")
    with pytest.raises(AssertionError):
        _button(view, "resign")


async def test_solo_board_actions_refresh_the_board_in_place() -> None:
    state = _state(turn=0)
    snapshot = _snapshot(state, kind="portau_solo", message_id=100)
    after_state = _state(board=_board((0, "AS"), (1, "2S"), (12, "KS")), scores=(2, 0), turn=0)
    after_snapshot = _snapshot(after_state, kind="portau_solo", message_id=100)
    play = AsyncMock(return_value=after_snapshot)
    services = _services(state, snapshot, play=play)
    client = _client_with_users()
    view = PortauView(snapshot, services, client=cast(Any, client))
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "hand:play:0").callback(as_interaction(interaction))

    play.assert_awaited_once_with(snapshot.game.game_id, 7, "play:0")
    assert isinstance(interaction.edit_original[-1]["view"], PortauView)
    assert client.message.edits == []


async def test_solo_board_joker_choose_defers_then_edits_in_place() -> None:
    state = _state(hands=[[JOKER, "2S", "5S", "9S"], ["3S", "6S", "8S", "10S"]])
    snapshot = _snapshot(state, kind="portau_solo", message_id=100)
    client = _client_with_users()
    view = PortauView(snapshot, _services(state, snapshot), client=cast(Any, client))
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "hand:play:0").callback(as_interaction(interaction))

    assert interaction.response.defer_calls
    assert interaction.response.edits == []
    picker = interaction.edit_original[-1]["view"]
    assert isinstance(picker, PortauView)
    assert picker.joker_index == 0


async def test_finished_solo_board_offers_play_again() -> None:
    state = _state(board=[RANKS[slot] + "S" for slot in range(SLOTS)])
    snapshot = _snapshot(state, kind="portau_solo", status=GameStatus.FINISHED, bet=0)
    snapshot.players[0].outcome = Outcome.WIN
    view = PortauView(snapshot, _services(state, snapshot))

    assert _button(view, "again").label == "Play again"
    assert any("You win" in text for text in _texts(view))


async def test_opening_reveal_flips_all_hands_and_board_at_once(
    _mock_reveal_sleep: AsyncMock,
) -> None:
    state = VERSUS.initial([7, 9], seed="seed", bet=0)
    snapshot = _snapshot(state, message_id=100)
    services = _services(state, snapshot)
    client = _client_with_users()
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    returned = await animate_portau_start(
        as_interaction(interaction),
        snapshot,
        services,
        client=cast(Any, client),
        opening=True,
    )

    assert returned is snapshot
    _mock_reveal_sleep.assert_awaited_once_with(CARD_DELAY)
    view = interaction.edit_original[-1]["view"]
    assert isinstance(view, PortauView)
    assert view.revealing is True
    assert view.animated_board == frozenset(slot for slot, card in enumerate(state.board) if card is not None)
    assert len(view.animated_hands) == 8
    buttons = _buttons(view)
    assert buttons
    assert all(button.disabled for button in buttons)


async def test_solo_bot_first_opening_then_bot_turn_reveals(
    _mock_reveal_sleep: AsyncMock,
) -> None:
    initial = SOLO.initial([7], seed="s0", bet=0)
    assert initial.turn == 1
    after = SOLO.act(initial, 0, "auto")
    initial_snapshot = _snapshot(initial, kind="portau_solo", message_id=100)
    after_snapshot = _snapshot(after, kind="portau_solo", message_id=100)
    services = _services(initial, initial_snapshot, play=AsyncMock(return_value=after_snapshot))
    client = _client_with_users()
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    returned = await animate_portau_start(
        as_interaction(interaction),
        initial_snapshot,
        services,
        client=cast(Any, client),
        opening=True,
    )

    assert returned is after_snapshot
    services.game.play.assert_awaited_once_with(initial_snapshot.game.game_id, 7, "auto")
    views = [entry["view"] for entry in interaction.edit_original]
    assert len(views) == 3  # opening flip, bot board card, bot draw
    assert all(isinstance(view, PortauView) and view.revealing for view in views)
    assert len(views[0].animated_hands) == 8
    assert views[0].animated_board == frozenset(slot for slot, card in enumerate(initial.board) if card is not None)
    assert len(views[1].animated_board) == 1
    assert views[2].animated_hands == frozenset({(1, 3)})
    assert _mock_reveal_sleep.await_count == 3


async def test_playing_a_card_reveals_board_then_draw_for_two_players(
    _mock_reveal_sleep: AsyncMock,
) -> None:
    state = _state()
    snapshot = _snapshot(state)
    after_state = VERSUS.act(state, 0, "play:0")
    after_snapshot = _snapshot(after_state)
    play = AsyncMock(return_value=after_snapshot)
    services = _services(state, snapshot, play=play)
    client = _client_with_users()
    view = PortauHandView(snapshot, services, user_id=7)
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "hand:play:0").callback(as_interaction(interaction))

    play.assert_awaited_once_with(snapshot.game.game_id, 7, "play:0")
    views = [entry["view"] for entry in client.message.edits]
    assert len(views) == 3  # board card, drawn card, settled board
    assert isinstance(views[0], PortauView) and views[0].revealing
    assert views[0].animated_board == frozenset({1})
    assert views[0].animated_hands == frozenset()
    assert isinstance(views[1], PortauView) and views[1].revealing
    assert views[1].animated_board == frozenset()
    assert views[1].animated_hands == frozenset({(0, 3)})
    assert [view.turn_seat for view in views] == [0, 0, None]
    assert any(f"{emojis.TURN_ARROW} **<@7>**" in text for text in _texts(views[0]))
    assert any(f"{emojis.BLANK_BLOCK} **<@9>**" in text for text in _texts(views[0]))
    assert isinstance(views[2], PortauView) and not views[2].revealing
    assert _mock_reveal_sleep.await_count == 2


async def test_joker_steal_reveals_board_and_joker_together(
    _mock_reveal_sleep: AsyncMock,
) -> None:
    state = _state(board=_board((0, "AS"), (6, JOKER)), hands=[["7S", "2S", "3S", "4S"], ["5S", "6S", "8S", "9S"]])
    snapshot = _snapshot(state)
    after_state = VERSUS.act(state, 0, "play:0")
    after_snapshot = _snapshot(after_state)
    services = _services(state, snapshot, play=AsyncMock(return_value=after_snapshot))
    client = _client_with_users()
    view = PortauHandView(snapshot, services, user_id=7)
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "hand:play:0").callback(as_interaction(interaction))

    views = [entry["view"] for entry in client.message.edits]
    assert len(views) == 2  # steal step + settled board
    assert isinstance(views[0], PortauView) and views[0].revealing
    assert views[0].animated_board == frozenset({6})
    assert views[0].animated_hands == frozenset({(0, 3)})
    assert _mock_reveal_sleep.await_count == 1


async def test_discard_all_reveals_four_cards_together(
    _mock_reveal_sleep: AsyncMock,
) -> None:
    board = _board((0, "AS"), (1, "2S"), (2, "3S"), (3, "4S"), (12, "KS"))
    state = _state(
        board=board,
        hands=[["AS", "2S", "3S", "4S"], ["5S", "6S", "7S", "8S"]],
        deck=["9S", "10S", "JS", "QS", "KS"],
    )
    snapshot = _snapshot(state)
    after_state = VERSUS.act(state, 0, "discard")
    after_snapshot = _snapshot(after_state)
    services = _services(state, snapshot, play=AsyncMock(return_value=after_snapshot))
    client = _client_with_users()
    view = PortauHandView(snapshot, services, user_id=7)
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "hand:discard").callback(as_interaction(interaction))

    views = [entry["view"] for entry in client.message.edits]
    assert len(views) == 2  # discard step + settled board
    assert isinstance(views[0], PortauView) and views[0].revealing
    assert views[0].animated_hands == frozenset({(0, 0), (0, 1), (0, 2), (0, 3)})
    assert _mock_reveal_sleep.await_count == 1


async def test_solo_human_play_reveals_human_then_bot_cards(
    _mock_reveal_sleep: AsyncMock,
) -> None:
    old = SOLO.initial([7], seed="s1", bet=0)
    action = "play:0"
    after = SOLO.act(old, 0, action)
    snapshot = _snapshot(old, kind="portau_solo", message_id=100)
    after_snapshot = _snapshot(after, kind="portau_solo", message_id=100)
    services = _services(old, snapshot, play=AsyncMock(return_value=after_snapshot))
    services.game.state = lambda game: PortauState.model_validate(game.state)
    client = _client_with_users()
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _animate_action(
        as_interaction(interaction),
        old_state=old,
        snapshot=after_snapshot,
        services=services,
        action=action,
        seat=0,
        client=cast(Any, client),
    )

    views = [entry["view"] for entry in interaction.edit_original]
    assert len(views) == 5  # human board, human draw, bot board, bot draw, settled
    assert [view.revealing for view in views] == [True, True, True, True, False]
    assert views[0].animated_board == frozenset({12})
    assert views[1].animated_hands == frozenset({(0, 3)})
    assert views[2].animated_board == frozenset({7})
    assert views[3].animated_hands == frozenset({(1, 3)})
    assert [view.turn_seat for view in views] == [0, 0, 1, 1, None]
    assert _mock_reveal_sleep.await_count == 4


async def test_trade_reveals_only_the_new_hand_card(
    _mock_reveal_sleep: AsyncMock,
) -> None:
    state = _state(scores=(4, 0), hands=[["2S", "7S", "5S", "9S"], ["3S", "6S", "8S", "10S"]])
    snapshot = _snapshot(state)
    after_state = VERSUS.act(state, 0, "trade:0")
    after_snapshot = _snapshot(after_state)
    services = _services(state, snapshot, play=AsyncMock(return_value=after_snapshot))
    client = _client_with_users()
    view = PortauHandView(snapshot, services, user_id=7)
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "hand:trade:0").callback(as_interaction(interaction))

    views = [entry["view"] for entry in client.message.edits]
    assert len(views) == 2
    assert isinstance(views[0], PortauView) and views[0].revealing
    assert views[0].animated_board == frozenset()
    assert views[0].animated_hands == frozenset({(0, 3)})
    assert isinstance(views[1], PortauView) and not views[1].revealing
    assert _mock_reveal_sleep.await_count == 1


async def test_refresh_rebuilds_a_waiting_hand_panel() -> None:
    waiting_state = _state(turn=1)
    snapshot = _snapshot(waiting_state)
    active_state = waiting_state.model_copy(update={"turn": 0})
    current = snapshot.model_copy(update={"game": snapshot.game.model_copy(update={"state": active_state.model_dump(mode="json")})})
    services = _services(waiting_state, snapshot, get=AsyncMock(return_value=current))
    services.game.state = lambda game: PortauState.model_validate(game.state)
    view = PortauHandView(snapshot, services, user_id=7)
    interaction = FakeInteraction(user_id=7)

    await _button(view, "hand:refresh").callback(as_interaction(interaction))

    services.game.get.assert_awaited_once_with(snapshot.game.game_id)
    assert interaction.response.defer_calls
    refreshed = interaction.edit_original[-1]["view"]
    assert isinstance(refreshed, PortauHandView)
    assert _button(refreshed, "hand:play:0").disabled is False


async def test_finished_boards_and_panels_keep_disabled_buttons() -> None:
    full_state = _state(board=[RANKS[slot] + "S" for slot in range(SLOTS)])
    solo_snapshot = _snapshot(full_state, kind="portau_solo", status=GameStatus.FINISHED, bet=0)
    solo_snapshot.players[0].outcome = Outcome.WIN
    solo_view = PortauView(solo_snapshot, _services(full_state, solo_snapshot))

    assert _button(solo_view, "hand:play:0").disabled is True
    assert _button(solo_view, "hand:trade:0").disabled is True
    assert _button(solo_view, "again").disabled is False

    versus_snapshot = _snapshot(full_state, status=GameStatus.FINISHED)
    versus_snapshot.players[0].outcome = Outcome.WIN
    versus_snapshot.players[1].outcome = Outcome.LOSS
    versus_view = PortauView(versus_snapshot, _services(full_state, versus_snapshot))

    assert _button(versus_view, "open_hand").disabled is True
    assert _button(versus_view, "resign").disabled is True

    panel = PortauHandView(versus_snapshot, _services(full_state, versus_snapshot), user_id=7)
    assert _button(panel, "hand:play:0").disabled is True
    assert _button(panel, "hand:trade:0").disabled is True
    assert _button(panel, "hand:refresh").disabled is False


async def test_group_dm_board_has_inline_controls_and_updates_in_place() -> None:
    state = _state(turn=0)
    snapshot = _snapshot(state, guild_id=None, message_id=100)
    after_state = VERSUS.act(state, 0, "play:0")
    after_snapshot = _snapshot(after_state, guild_id=None, message_id=100)
    play = AsyncMock(return_value=after_snapshot)
    services = _services(state, snapshot, play=play)
    services.game.state = lambda game: PortauState.model_validate(game.state)
    client = _client_with_users()
    view = PortauView(snapshot, services, client=cast(Any, client))

    assert _button(view, "hand:play:0").disabled is False
    assert _button(view, "resign").disabled is False
    with pytest.raises(AssertionError):
        _button(view, "open_hand")

    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)
    await _button(view, "hand:play:0").callback(as_interaction(interaction))

    play.assert_awaited_once_with(snapshot.game.game_id, 7, "play:0")
    assert isinstance(interaction.edit_original[-1]["view"], PortauView)
    assert client.message.edits == []


async def test_open_hand_sends_an_ephemeral_panel_to_a_player() -> None:
    state = _state()
    snapshot = _snapshot(state)
    client = _client_with_users()
    view = PortauView(snapshot, _services(state, snapshot), client=cast(Any, client))
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "open_hand").callback(as_interaction(interaction))

    assert interaction.response.defer_calls
    assert interaction.response.defer_calls[0].get("ephemeral") is True
    send = interaction.followup.messages[0]
    assert send["ephemeral"] is True
    assert isinstance(send["view"], PortauHandView)


async def test_open_hand_rejects_a_non_player() -> None:
    state = _state()
    snapshot = _snapshot(state)
    view = PortauView(snapshot, _services(state, snapshot))
    interaction = FakeInteraction(user_id=99)

    await _button(view, "open_hand").callback(as_interaction(interaction))

    send = interaction.followup.messages[0]
    assert "not playing" in send["args"][0]
    assert "view" not in send


async def test_hand_panel_has_play_and_trade_rows_and_disables_fresh_cards() -> None:
    state = _state(fresh=[[False, False, True, False], [False] * HAND_SIZE], scores=(4, 0))
    snapshot = _snapshot(state)
    view = PortauHandView(snapshot, _services(state, snapshot), user_id=7)

    play_buttons = [button for button in _buttons(view) if ":hand:play:" in (button.custom_id or "")]
    trade_buttons = [button for button in _buttons(view) if ":hand:trade:" in (button.custom_id or "")]
    assert len(play_buttons) == HAND_SIZE
    assert len(trade_buttons) == HAND_SIZE
    assert play_buttons[0].disabled is False
    assert trade_buttons[2].disabled is True  # fresh from a trade
    assert any("Trade a card" in text for text in _texts(view))


async def test_hand_panel_waits_for_the_other_player() -> None:
    state = _state(turn=1)
    snapshot = _snapshot(state)
    view = PortauHandView(snapshot, _services(state, snapshot), user_id=7)

    buttons = _buttons(view)
    actions = [
        button for button in buttons if ":hand:play:" in (button.custom_id or "") or ":hand:trade:" in (button.custom_id or "")
    ]
    assert len(actions) == HAND_SIZE * 2
    assert all(button.disabled for button in actions)
    refresh = _button(view, "hand:refresh")
    assert refresh.disabled is False
    assert f"{emojis.TURN_ARROW} Waiting for <@9> to move." in "\n".join(_texts(view))
    assert "-# Waiting for the other player." in _texts(view)


async def test_a_play_button_calls_the_service_and_refreshes_board_and_panel() -> None:
    state = _state()
    snapshot = _snapshot(state)
    after_state = _state(board=_board((0, "AS"), (1, "2S"), (12, "KS")), scores=(2, 0), turn=1)
    after_snapshot = _snapshot(after_state)
    play = AsyncMock(return_value=after_snapshot)
    services = _services(state, snapshot, play=play)
    client = _client_with_users()
    view = PortauHandView(snapshot, services, user_id=7)
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "hand:play:0").callback(as_interaction(interaction))

    play.assert_awaited_once_with(snapshot.game.game_id, 7, "play:0")
    assert interaction.response.defer_calls
    assert isinstance(interaction.edit_original[-1]["view"], PortauHandView)
    assert client.message.edits
    assert isinstance(client.message.edits[-1]["view"], PortauView)


async def test_joker_play_offers_a_slot_picker_and_back() -> None:
    state = _state(hands=[[JOKER, "2S", "5S", "9S"], ["3S", "6S", "8S", "10S"]])
    snapshot = _snapshot(state)
    view = PortauHandView(snapshot, _services(state, snapshot), user_id=7)
    interaction = FakeInteraction(user_id=7)

    await _button(view, "hand:play:0").callback(as_interaction(interaction))

    assert interaction.response.defer_calls
    picker = interaction.edit_original[-1]["view"]
    assert isinstance(picker, PortauHandView)
    assert picker.joker_index == 0
    slot_buttons = [button for button in _buttons(picker) if ":hand:play:0:" in (button.custom_id or "")]
    assert len(slot_buttons) == SLOTS - 2  # A and K are occupied
    assert _button(picker, "hand:cancel").label == "Back"

    cancel = FakeInteraction(user_id=7)
    await _button(picker, "hand:cancel").callback(as_interaction(cancel))
    assert cancel.response.defer_calls
    assert isinstance(cancel.edit_original[-1]["view"], PortauHandView)
    assert cancel.edit_original[-1]["view"].joker_index is None


async def test_picking_a_joker_slot_plays_it() -> None:
    state = _state(hands=[[JOKER, "2S", "5S", "9S"], ["3S", "6S", "8S", "10S"]])
    snapshot = _snapshot(state)
    play = AsyncMock(return_value=snapshot)
    services = _services(state, snapshot, play=play)
    client = _client_with_users()
    view = PortauHandView(snapshot, services, user_id=7, joker_index=0)
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "hand:play:0:6").callback(as_interaction(interaction))

    play.assert_awaited_once_with(snapshot.game.game_id, 7, "play:0:6")


async def test_discard_all_button_is_only_shown_when_stuck() -> None:
    board = _board((0, "AS"), (1, "2S"), (2, "3S"), (3, "4S"))
    stuck = _state(
        board=board,
        hands=[["AS", "2S", "3S", "4S"], ["5S", "6S", "7S", "8S"]],
        deck=["9S", "10S", "JS", "QS"],
    )
    snapshot = _snapshot(stuck)
    play = AsyncMock(return_value=snapshot)
    services = _services(stuck, snapshot, play=play)
    client = _client_with_users()
    view = PortauHandView(snapshot, services, user_id=7)
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    discard = _button(view, "hand:discard")
    assert discard.label == "Discard all"
    await discard.callback(as_interaction(interaction))
    play.assert_awaited_once_with(snapshot.game.game_id, 7, "discard")


async def test_stale_hand_action_shows_an_error_and_refreshes() -> None:
    state = _state()
    snapshot = _snapshot(state)
    play = AsyncMock(side_effect=StaleMove("That move was already made."))
    services = _services(state, snapshot, play=play, get=AsyncMock(return_value=snapshot))
    client = _client_with_users()
    view = PortauHandView(snapshot, services, user_id=7)
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "hand:play:0").callback(as_interaction(interaction))

    assert "already made" in interaction.followup.messages[0]["args"][0]
    assert isinstance(interaction.edit_original[-1]["view"], PortauHandView)
    assert client.message.edits


async def test_resign_calls_the_service_and_refreshes_the_board() -> None:
    state = _state()
    snapshot = _snapshot(state)
    resign = AsyncMock(return_value=snapshot)
    services = _services(state, snapshot, resign=resign)
    client = _client_with_users()
    view = PortauView(snapshot, services, client=cast(Any, client))
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, client)

    await _button(view, "resign").callback(as_interaction(interaction))

    resign.assert_awaited_once_with(snapshot.game.game_id, 7)
    assert interaction.response.defer_calls
    assert client.message.edits


async def test_play_again_starts_a_new_solo_game_on_the_same_message() -> None:
    finished_state = _state(board=[RANKS[slot] + "S" for slot in range(SLOTS)])
    finished = _snapshot(finished_state, kind="portau_solo", status=GameStatus.FINISHED, bet=0)
    fresh = _snapshot(_state(), kind="portau_solo")
    fresh.game.message_id = 100
    services = _services(finished_state, finished)
    services.game.create_lobby = AsyncMock(return_value=fresh)
    services.game.start = AsyncMock(return_value=fresh)
    services.game.attach_board = AsyncMock(return_value=fresh)
    view = PortauView(finished, services)
    interaction = FakeInteraction(user_id=7)
    interaction.client = cast(Any, _client_with_users())

    await _button(view, "again").callback(as_interaction(interaction))

    services.game.create_lobby.assert_awaited_once_with("portau_solo", 7, 1, 1000, stake=0)
    services.game.start.assert_awaited_once_with(fresh.game.game_id, 7)
    services.game.attach_board.assert_awaited_once_with(fresh.game.game_id, 1000, 100)
    assert isinstance(interaction.edit_original[-1]["view"], PortauView)


async def test_build_view_forwards_the_client() -> None:
    state = _state()
    snapshot = _snapshot(state)
    client = _client_with_users()
    view = build_view(snapshot, _services(state, snapshot), client=cast(Any, client))

    assert isinstance(view, PortauView)
    assert view.client is cast(Any, client)
