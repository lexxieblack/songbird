"""on_ready restore rebuilds one persistent view per board, exactly once."""

from typing import Any, cast

import discord
import pytest
from discord.ext import tasks

from songbird.bot import SongbirdBot
from songbird.config import Settings
from songbird.db.session import Database
from songbird.listeners import games as games_listener
from songbird.listeners.games import load_games_listener
from tests.support.discord import make_fake_bot
from tests.support.games import GamesHarness, make_harness

pytestmark = pytest.mark.db


def _builder(snapshot: Any, services: Any, *, seat: int | None = None) -> discord.ui.View:
    del services
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="x", custom_id=f"game:{snapshot.game.game_id}:{seat}"))
    return view


async def _ready(bot: SongbirdBot) -> None:
    callback = next(listener for listener in cast(Any, bot).listeners if listener.__name__ == "on_ready")
    await callback()


async def test_restore_registers_the_canonical_board_once(
    db: Database,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)
    await harness.game.attach_board(lobby.game.game_id, 1000, 555)

    bot = make_fake_bot(settings)
    cast(Any, bot).services.game = harness.game
    monkeypatch.setattr(games_listener, "RENDERERS", {"dummy": _builder})
    monkeypatch.setattr(tasks.Loop, "start", lambda _self: None)
    load_games_listener(bot)

    await _ready(bot)
    await _ready(bot)

    views = cast(Any, bot).views
    assert [message_id for _, message_id in views if message_id is not None] == [555]
    assert sum(1 for _, message_id in views if message_id is None) == 1  # the persistent Daily button


async def test_restore_registers_every_dm_board(
    db: Database,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, None, None, stake=0, invitee_id=2)
    await harness.game.attach_seat_board(lobby.game.game_id, 0, 2000, 556)
    await harness.game.attach_seat_board(lobby.game.game_id, 1, 2001, 557)

    bot = make_fake_bot(settings)
    cast(Any, bot).services.game = harness.game
    monkeypatch.setattr(games_listener, "RENDERERS", {"dummy": _builder})
    monkeypatch.setattr(tasks.Loop, "start", lambda _self: None)
    load_games_listener(bot)

    await _ready(bot)

    views = cast(Any, bot).views
    assert [message_id for _, message_id in views if message_id is not None] == [556, 557]


async def test_a_game_without_a_renderer_is_skipped(
    db: Database,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness: GamesHarness = make_harness(db)
    lobby = await harness.game.create_lobby("dummy", 1, 1, 1000, stake=0)
    await harness.game.attach_board(lobby.game.game_id, 1000, 558)

    bot = make_fake_bot(settings)
    cast(Any, bot).services.game = harness.game
    monkeypatch.setattr(games_listener, "RENDERERS", {})
    monkeypatch.setattr(tasks.Loop, "start", lambda _self: None)
    load_games_listener(bot)

    await _ready(bot)

    views = cast(Any, bot).views
    assert [message_id for _, message_id in views if message_id is not None] == []
