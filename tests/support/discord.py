"""Recording fakes for the py-cord objects Songbird touches.

The fakes duck-type the real API but are not subclasses, so the cast helpers are
the only place a caller meets a plain fake as a real py-cord type.
"""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.config import Settings
from songbird.models.server_settings import ServerSettings
from songbird.models.user_settings import UserSettings
from songbird.utils.logging import get_logger


class FakeResponse:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def defer(self, **kwargs: Any) -> None:
        self.calls.append(("defer", kwargs))

    async def send_message(self, **kwargs: Any) -> None:
        self.calls.append(("send_message", kwargs))

    async def send_modal(self, modal: object) -> None:
        self.calls.append(("send_modal", {"modal": modal}))

    async def edit_message(self, **kwargs: Any) -> None:
        self.calls.append(("edit_message", kwargs))


class FakeFollowup:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def send(self, **kwargs: Any) -> None:
        self.calls.append(("send", kwargs))

    async def delete(self, **kwargs: Any) -> None:
        self.calls.append(("delete", kwargs))


def make_member(**overrides: Any) -> discord.Member:
    return cast(discord.Member, MagicMock(spec=discord.Member, **overrides))


def make_guild(**overrides: Any) -> discord.Guild:
    return cast(discord.Guild, MagicMock(spec=discord.Guild, **overrides))


def make_channel(**overrides: Any) -> discord.TextChannel:
    return cast(discord.TextChannel, MagicMock(spec=discord.TextChannel, **overrides))


def make_message(**overrides: Any) -> discord.Message:
    overrides.setdefault("attachments", [])
    overrides.setdefault("content", "")
    overrides.setdefault("embeds", [])
    overrides.setdefault("stickers", [])
    overrides.setdefault("webhook_id", None)
    overrides.setdefault("edited_at", None)
    return cast(discord.Message, MagicMock(spec=discord.Message, **overrides))


class FakeCtx:
    def __init__(self, user_authorised: bool = False) -> None:
        self.author = make_member()
        self.guild = make_guild()
        self.channel = make_channel()
        self.followup = FakeFollowup()
        self.interaction = SimpleNamespace(response=FakeResponse())
        # cogs/bot.py reaches the interaction response through ctx.response.
        self.response = self.interaction.response
        self.user_authorised = user_authorised

        self.respond_calls: list[dict[str, Any]] = []
        self.last_embed: discord.Embed | None = None
        self.last_ephemeral: bool | None = None
        self.defer_calls: list[dict[str, Any]] = []
        self.sent_modals: list[object] = []
        self.delete_calls: list[dict[str, Any]] = []
        self.deferred = False

    def is_user_authorised(self) -> bool:
        return self.user_authorised

    async def defer(self, **kwargs: Any) -> None:
        self.defer_calls.append(kwargs)
        self.deferred = True

    async def respond(self, *args: Any, **kwargs: Any) -> None:
        self.respond_calls.append({"args": args, **kwargs})
        self.last_embed = kwargs.get("embed")
        self.last_ephemeral = kwargs.get("ephemeral")

    async def send_modal(self, modal: object) -> None:
        self.sent_modals.append(modal)

    async def delete(self, **kwargs: Any) -> None:
        self.delete_calls.append(kwargs)


async def _not_banned(_value: object) -> bool:
    return False


class FakeBot:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.services = SimpleNamespace(
            management=SimpleNamespace(is_user_banned=_not_banned, is_guild_banned=_not_banned),
            guilds=None,
            chat=None,
            user_settings=SimpleNamespace(
                get=AsyncMock(return_value=UserSettings(chat_hint_seen=True)),
                ensure=AsyncMock(return_value=UserSettings(chat_hint_seen=True)),
                update=AsyncMock(return_value=UserSettings(chat_hint_seen=True)),
            ),
            memory=SimpleNamespace(
                count=AsyncMock(return_value=0),
                list=AsyncMock(return_value=[]),
                find=AsyncMock(return_value=None),
                create=AsyncMock(return_value=None),
                update=AsyncMock(return_value=None),
                delete=AsyncMock(return_value=True),
                delete_all=AsyncMock(return_value=0),
            ),
            server_settings=SimpleNamespace(
                get=AsyncMock(return_value=ServerSettings()),
                ensure=AsyncMock(return_value=ServerSettings()),
                update_ai=AsyncMock(return_value=ServerSettings()),
                update_logging=AsyncMock(return_value=ServerSettings()),
                update_roles=AsyncMock(return_value=ServerSettings()),
                clear_log_channel=AsyncMock(return_value=None),
                clear_role=AsyncMock(return_value=None),
            ),
            member_roles=SimpleNamespace(
                record=AsyncMock(return_value=None),
                take=AsyncMock(return_value=None),
                count_for_guild=AsyncMock(return_value=0),
                forget_guild=AsyncMock(return_value=0),
                purge_expired=AsyncMock(return_value=0),
            ),
            feedback=None,
            db=None,
            llm=None,
            translation=None,
            image_translation=None,
            link_fixer=None,
            wolfram=None,
            currency=None,
            gif=None,
            blackwall=None,
            bot_settings=None,
        )
        self.user = SimpleNamespace(
            id=0,
            name="Songbird",
            display_name="Songbird",
            display_avatar=SimpleNamespace(url=""),
        )
        self.app_info = SimpleNamespace(bot_public=True)
        self.latency = 0.0
        self.logger = get_logger(__name__)
        self.listeners: list[Callable[..., Any]] = []
        self.cogs: list[object] = []
        self.application_commands: list[object] = []
        self.presence: list[tuple[str, str | None]] = []

    def walk_application_commands(self) -> list[object]:
        return self.application_commands

    async def apply_presence(self, status: str, activity: str | None) -> None:
        self.presence.append((status, activity))

    def listen(self) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(callback: Callable[..., Any]) -> Callable[..., Any]:
            self.listeners.append(callback)
            return callback

        return decorator

    async def is_owner(self, _user: object) -> bool:
        return False

    def get_channel(self, _channel_id: int) -> None:
        return None

    async def fetch_channel(self, _channel_id: int) -> discord.abc.GuildChannel:
        response = cast(Any, SimpleNamespace(status=404, reason="Not Found"))
        raise discord.NotFound(response, "unknown channel")

    def get_guild(self, _guild_id: int) -> object:
        return SimpleNamespace()

    def message_owner(self, _message: str) -> None:
        return None

    def add_cog(self, cog: object) -> None:
        self.cogs.append(cog)


def make_fake_bot(settings: Settings) -> SongbirdBot:
    return cast(SongbirdBot, FakeBot(settings))


def make_fake_ctx() -> discord.ApplicationContext:
    return cast(discord.ApplicationContext, FakeCtx())


@pytest.fixture
def fake_bot(settings: Settings) -> SongbirdBot:
    return make_fake_bot(settings)


@pytest.fixture
def fake_ctx() -> discord.ApplicationContext:
    return make_fake_ctx()
