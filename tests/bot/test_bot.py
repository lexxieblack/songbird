"""SongbirdBot construction, startup, shutdown and helper methods."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.config import Settings
from songbird.db.models.management.bot_settings import BotStatus
from songbird.games.battleship import BattleshipEngine
from songbird.games.blackjack import BlackjackEngine
from songbird.games.connect4 import Connect4Engine
from songbird.games.deathroll import DeathrollEngine
from songbird.games.hangman import HangmanEngine
from songbird.games.portau import PortauEngine, SoloPortauEngine
from songbird.games.tictactoe import SoloTicTacToeEngine, TicTacToeEngine
from songbird.services.container import ServiceContainer
from tests.support.bot_settings import make_bot_settings

pytestmark = pytest.mark.discord

EXTENSIONS = ["songbird.cogs.llm_cog", "songbird.cogs.tools_cog"]
_GAMES = {
    "battleship": BattleshipEngine(),
    "blackjack": BlackjackEngine(),
    "connect4": Connect4Engine(),
    "deathroll": DeathrollEngine(),
    "deathroll_free": DeathrollEngine(free=True),
    "hangman": HangmanEngine(["planet"]),
    "portau": PortauEngine(),
    "portau_solo": SoloPortauEngine(),
    "tictactoe": TicTacToeEngine(),
    "tictactoe_solo": SoloTicTacToeEngine(),
}


def _class_property(value: Any) -> property:
    return property(lambda _self: value)


def _response(status: int, reason: str) -> Any:
    return SimpleNamespace(status=status, reason=reason)


def _prepare_ready(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
    *,
    guilds: list[Any] | None = None,
    banned: list[int] | None = None,
    has_user: bool = True,
) -> None:
    """Default Discord state for on_ready; tests add guilds, bans, or stored settings."""
    connected = list(guilds or [])
    user = SimpleNamespace(name="Songbird") if has_user else None
    monkeypatch.setattr(SongbirdBot, "user", _class_property(user))
    monkeypatch.setattr(SongbirdBot, "guilds", _class_property(connected))
    monkeypatch.setattr(bot, "application_info", AsyncMock(return_value=SimpleNamespace()))
    monkeypatch.setattr(bot, "change_presence", AsyncMock())
    monkeypatch.setattr(
        bot.services,
        "management",
        SimpleNamespace(banned_guild_ids=AsyncMock(return_value=list(banned or []))),
    )


def test_constructor_sets_intents_and_owner(bot: SongbirdBot, settings: Settings) -> None:
    assert bot.owner_id == settings.bot.owner_id
    assert bot.intents.members is True
    assert bot.intents.messages is True
    assert bot.intents.message_content is True
    assert bot.intents.guilds is True
    assert bot.intents.moderation is True
    assert bot.intents.voice_states is True
    assert bot.intents.presences is False
    assert bot.intents.reactions is False
    assert bot.default_command_integration_types == {
        discord.IntegrationType.guild_install,
        discord.IntegrationType.user_install,
    }


@pytest.mark.parametrize(("debug_guild_id", "expected"), [(42, [42]), (None, None)])
def test_constructor_passes_debug_guild(
    settings: Settings,
    debug_guild_id: int | None,
    expected: list[int] | None,
) -> None:
    debug_settings = settings.model_copy(update={"bot": settings.bot.model_copy(update={"debug_guild_id": debug_guild_id})})

    bot = SongbirdBot(
        debug_settings,
        cast(ServiceContainer, SimpleNamespace(game=SimpleNamespace(kinds=lambda: sorted(_GAMES)))),
    )

    assert bot.debug_guilds == expected


def test_constructor_stores_settings_and_services(settings: Settings) -> None:
    services = cast(ServiceContainer, SimpleNamespace(game=SimpleNamespace(kinds=lambda: sorted(_GAMES))))

    bot = SongbirdBot(settings, services)

    assert bot.settings is settings
    assert bot.services is services


async def test_on_ready_syncs_guilds_sets_presence_and_leaves_banned(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    banned_guild = SimpleNamespace(id=2, name="banned", leave=AsyncMock())
    allowed_guild = SimpleNamespace(id=1, name="allowed", leave=AsyncMock())
    _prepare_ready(bot, monkeypatch, guilds=[allowed_guild, banned_guild], banned=[2])

    await bot.on_ready()

    cast(Any, bot.services.guilds.sync).assert_awaited_once_with({1, 2})
    presence = bot.change_presence.await_args.kwargs  # type: ignore[attr-defined]
    assert presence["status"] is discord.Status.online
    assert presence["activity"].name == bot.settings.bot.activity
    banned_guild.leave.assert_awaited_once()
    allowed_guild.leave.assert_not_awaited()


async def test_on_ready_uses_stored_bot_settings(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare_ready(bot, monkeypatch)
    monkeypatch.setattr(
        bot.services,
        "bot_settings",
        SimpleNamespace(ensure=AsyncMock(return_value=make_bot_settings(BotStatus.DND, "Stored status"))),
    )

    await bot.on_ready()

    presence = bot.change_presence.await_args.kwargs  # type: ignore[attr-defined]
    assert presence["status"] is discord.Status.dnd
    assert presence["activity"].name == "Stored status"


async def test_on_ready_clears_status_message_when_stored_activity_is_none(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare_ready(bot, monkeypatch)
    monkeypatch.setattr(
        bot.services,
        "bot_settings",
        SimpleNamespace(ensure=AsyncMock(return_value=make_bot_settings(BotStatus.ONLINE, None))),
    )

    await bot.on_ready()

    presence = bot.change_presence.await_args.kwargs  # type: ignore[attr-defined]
    assert presence["activity"] is None


async def test_on_ready_falls_back_to_config_when_settings_load_fails(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare_ready(bot, monkeypatch)
    ensure = AsyncMock(side_effect=RuntimeError("db down"))
    monkeypatch.setattr(bot.services, "bot_settings", SimpleNamespace(ensure=ensure))

    await bot.on_ready()

    presence = bot.change_presence.await_args.kwargs  # type: ignore[attr-defined]
    assert presence["status"] is discord.Status.online
    assert presence["activity"].name == bot.settings.bot.activity
    ensure.assert_awaited_once_with(bot.settings.bot.status, bot.settings.bot.activity)


async def test_on_ready_continues_after_guild_leave_failure(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    http_error = discord.HTTPException(cast(Any, SimpleNamespace(status=500, reason="server error")), "no")
    failing_guild = SimpleNamespace(id=2, name="banned", leave=AsyncMock(side_effect=http_error))
    next_guild = SimpleNamespace(id=3, name="banned too", leave=AsyncMock())
    _prepare_ready(bot, monkeypatch, guilds=[failing_guild, next_guild], banned=[2, 3])

    await bot.on_ready()

    failing_guild.leave.assert_awaited_once()
    next_guild.leave.assert_awaited_once()


async def test_on_ready_handles_missing_user(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare_ready(bot, monkeypatch, has_user=False)

    await bot.on_ready()

    bot.change_presence.assert_awaited_once()  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("owner_id", "user_id", "expected"),
    [(5, 5, True), (5, 6, False), (None, 1, False)],
)
async def test_is_owner(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
    owner_id: int | None,
    user_id: int,
    expected: bool,
) -> None:
    monkeypatch.setattr(bot, "owner_id", owner_id)

    assert await bot.is_owner(cast(discord.User, SimpleNamespace(id=user_id))) is expected


async def test_message_owner_returns_false_without_owner(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot, "owner_id", None)

    assert await bot.message_owner("hi") is False


async def test_message_owner_returns_false_when_user_fetch_fails(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot, "owner_id", 5)
    monkeypatch.setattr(bot, "get_user", lambda _user_id: None)
    monkeypatch.setattr(
        bot,
        "fetch_user",
        AsyncMock(side_effect=discord.NotFound(_response(404, "Not Found"), "x")),
    )

    assert await bot.message_owner("hi") is False


async def test_message_owner_sends_dm(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    send = AsyncMock()
    monkeypatch.setattr(bot, "owner_id", 5)
    monkeypatch.setattr(bot, "get_user", lambda _user_id: SimpleNamespace(send=send))

    assert await bot.message_owner("hi") is True
    send.assert_awaited_once_with("hi")


async def test_message_owner_fetches_uncached_owner(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    send = AsyncMock()
    fetch_user = AsyncMock(return_value=SimpleNamespace(send=send))
    monkeypatch.setattr(bot, "owner_id", 5)
    monkeypatch.setattr(bot, "get_user", lambda _user_id: None)
    monkeypatch.setattr(bot, "fetch_user", fetch_user)

    assert await bot.message_owner("hi") is True
    fetch_user.assert_awaited_once_with(5)
    send.assert_awaited_once_with("hi")


async def test_message_owner_returns_false_when_dm_fails(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot, "owner_id", 5)
    monkeypatch.setattr(
        bot,
        "get_user",
        lambda _user_id: SimpleNamespace(send=AsyncMock(side_effect=discord.Forbidden(_response(403, "Forbidden"), "x"))),
    )

    assert await bot.message_owner("hi") is False


@pytest.mark.parametrize(
    "error",
    [
        discord.ExtensionAlreadyLoaded("x"),
        discord.ExtensionNotFound("x"),
        discord.ExtensionFailed("x", RuntimeError("boom")),
        RuntimeError("boom"),
    ],
)
async def test_load_cogs_swallows_each_failure(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    monkeypatch.setattr("songbird.cogs.EXTENSIONS", EXTENSIONS)
    calls: list[str] = []

    def load_extension(name: str) -> None:
        calls.append(name)
        raise error

    monkeypatch.setattr(bot, "load_extension", load_extension)

    bot.load_cogs()

    assert calls == EXTENSIONS


async def test_load_cogs_loads_every_extension(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("songbird.cogs.EXTENSIONS", EXTENSIONS)
    calls: list[str] = []
    monkeypatch.setattr(bot, "load_extension", calls.append)

    bot.load_cogs()

    assert calls == EXTENSIONS


async def test_close_cleans_services_and_listeners(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[object] = []
    unloaded: list[bool] = []
    parent_closed: list[bool] = []

    async def close_container(services: object) -> None:
        closed.append(services)

    async def bot_close(_self: discord.Client) -> None:
        parent_closed.append(True)

    monkeypatch.setattr("songbird.bot.close_container", close_container)
    monkeypatch.setattr("songbird.listeners.unload_listeners", lambda: unloaded.append(True))
    monkeypatch.setattr(discord.Client, "close", bot_close)

    await bot.close()

    assert closed == [bot.services]
    assert unloaded == [True]
    assert parent_closed == [True]


async def test_close_still_closes_when_service_teardown_fails(bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    unloaded: list[bool] = []
    parent_closed: list[bool] = []

    async def close_container(_services: object) -> None:
        raise RuntimeError("boom")

    async def bot_close(_self: discord.Client) -> None:
        parent_closed.append(True)

    monkeypatch.setattr("songbird.bot.close_container", close_container)
    monkeypatch.setattr("songbird.listeners.unload_listeners", lambda: unloaded.append(True))
    monkeypatch.setattr(discord.Client, "close", bot_close)

    await bot.close()

    assert unloaded == [True]
    assert parent_closed == [True]
