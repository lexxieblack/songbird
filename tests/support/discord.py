"""Recording fakes for the py-cord objects Songbird touches.

The fakes duck-type the real API but are not subclasses, so the cast helpers are
the only place a caller meets a plain fake as a real py-cord type.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.config import Settings
from songbird.db.models.games.daily import DailyStats, DailyStatus
from songbird.db.models.games.wallet import GameWallet
from songbird.games.battleship import BattleshipEngine
from songbird.games.blackjack import BlackjackEngine
from songbird.games.connect4 import Connect4Engine
from songbird.models.server_settings import ServerSettings
from songbird.models.user_settings import UserSettings
from songbird.services.attachments import AttachmentLoader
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
        self.next_message_id = 999

    async def send(self, content: Any = None, **kwargs: Any) -> SimpleNamespace:
        if content is not None:
            kwargs["content"] = content
        self.calls.append(("send", kwargs))
        return SimpleNamespace(id=self.next_message_id)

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
        self.channel_id = 123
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
            attachments=AttachmentLoader(settings.llm),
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
                update_netwatch=AsyncMock(return_value=ServerSettings()),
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
            search=None,
            currency=None,
            gif=None,
            blackwall=None,
            bot_settings=None,
            games={"battleship": BattleshipEngine(), "blackjack": BlackjackEngine(), "connect4": Connect4Engine()},
            game=SimpleNamespace(
                meta=MagicMock(),
                enabled=MagicMock(return_value=True),
                enabled_metas=MagicMock(return_value=[BattleshipEngine().meta, BlackjackEngine().meta, Connect4Engine().meta]),
                guild_settings=AsyncMock(return_value=SimpleNamespace(enabled=True, daily_channel_id=None, last_posted_on=None)),
                set_guild_enabled=AsyncMock(return_value=SimpleNamespace(enabled=True, daily_channel_id=None, last_posted_on=None)),
                create_lobby=AsyncMock(return_value=None),
                join=AsyncMock(return_value=None),
                leave=AsyncMock(return_value=None),
                kick=AsyncMock(return_value=None),
                start=AsyncMock(return_value=None),
                play=AsyncMock(return_value=None),
                attach_board=AsyncMock(return_value=None),
                attach_seat_board=AsyncMock(return_value=None),
            ),
            wallet=SimpleNamespace(
                get=AsyncMock(
                    return_value=GameWallet(
                        user_id=1,
                        balance=500,
                        lifetime_earned=0,
                        last_claim_on=None,
                        updated_at=datetime.now(UTC),
                    )
                ),
                history=AsyncMock(return_value=[]),
                claim=AsyncMock(return_value=None),
            ),
            leaderboard=SimpleNamespace(
                stats=AsyncMock(return_value=None),
                top=AsyncMock(return_value=[]),
                rating=AsyncMock(return_value=1000),
            ),
            daily=SimpleNamespace(
                start=AsyncMock(return_value=DailyStatus(day=datetime.now(UTC).date())),
                stats=AsyncMock(return_value=DailyStats()),
                leaderboard=AsyncMock(return_value=[]),
                set_channel=AsyncMock(return_value=SimpleNamespace(enabled=True, daily_channel_id=None, last_posted_on=None)),
                draft=MagicMock(return_value=""),
                type_letter=MagicMock(return_value=""),
                backspace=MagicMock(return_value=""),
                guess=AsyncMock(return_value=DailyStatus(day=datetime.now(UTC).date())),
            ),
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
        self.views: list[tuple[object, int | None]] = []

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

    def get_user(self, user_id: int) -> SimpleNamespace:
        return SimpleNamespace(id=user_id, name="tester", display_name="tester")

    async def fetch_user(self, user_id: int) -> SimpleNamespace:
        return self.get_user(user_id)

    def add_view(self, view: object, *, message_id: int | None = None) -> None:
        self.views.append((view, message_id))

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
