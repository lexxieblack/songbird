"""Management cog: ban CRUD messaging, owner gating and management-guild scoping."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import discord
import pytest
from discord.ext import commands

from songbird.bot import SongbirdBot
from songbird.cogs.management import ManagementCog
from songbird.db.models.management.bot_settings import BotStatus, UpdateBotSettings
from songbird.db.models.management.exceptions import GuildBanAlreadyExistsError, UserBanAlreadyExistsError
from songbird.db.models.management.guild_ban import GuildBan
from songbird.db.models.management.user_ban import UserBan
from tests.cogs._support import invoke
from tests.support.bot_settings import make_bot_settings
from tests.support.discord import FakeCtx
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, select_after

pytestmark = pytest.mark.discord

COMMANDS = {
    "ban_user": "ban-user",
    "unban_user": "unban-user",
    "list_user_bans": "list-user-bans",
    "ban_guild": "ban-guild",
    "unban_guild": "unban-guild",
    "list_guild_bans": "list-guild-bans",
    "settings_panel": "bot-settings",
}


def _fake(ctx: discord.ApplicationContext) -> FakeCtx:
    return cast(FakeCtx, ctx)


def _management(**overrides: Any) -> Any:
    methods: dict[str, Any] = {
        "ban_user": AsyncMock(),
        "unban_user": AsyncMock(return_value=True),
        "list_user_bans": AsyncMock(return_value=[]),
        "ban_guild": AsyncMock(),
        "unban_guild": AsyncMock(return_value=True),
        "list_guild_bans": AsyncMock(return_value=[]),
    }
    methods.update(overrides)
    return SimpleNamespace(**methods)


def _install(bot: SongbirdBot, service: Any) -> None:
    cast(Any, bot.services).management = service


def _bot_settings(**overrides: Any) -> Any:
    methods: dict[str, Any] = {
        "ensure": AsyncMock(return_value=make_bot_settings()),
        "find": AsyncMock(return_value=make_bot_settings()),
        "update": AsyncMock(return_value=make_bot_settings()),
    }
    methods.update(overrides)
    return SimpleNamespace(**methods)


def _install_bot_settings(bot: SongbirdBot, service: Any) -> None:
    cast(Any, bot.services).bot_settings = service


def _container_texts(view: object) -> list[str]:
    return [getattr(item, "content", "") for item in cast(Any, view).children[0].items]


@pytest.fixture
def cog(fake_bot: SongbirdBot) -> ManagementCog:
    return ManagementCog(fake_bot)


async def test_ban_user_rejects_invalid_id(cog: ManagementCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "ban_user", fake_ctx, user_id="not-a-number")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Invalid user ID."
    assert ctx.last_ephemeral is True


async def test_ban_user_reports_success_with_reason(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = _management()
    _install(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "ban_user", fake_ctx, user_id="123", reason="spam")

    service.ban_user.assert_awaited_once_with(actor_id=ctx.author.id, user_id=123, reason="spam")
    assert ctx.defer_calls == [{"ephemeral": True}]
    assert ctx.last_embed is not None
    assert ctx.last_embed.title == "Success"
    assert ctx.last_embed.description == "User **123** banned. Reason: spam"
    assert ctx.last_ephemeral is True


async def test_ban_user_reports_duplicate(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = _management(ban_user=AsyncMock(side_effect=UserBanAlreadyExistsError()))
    _install(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "ban_user", fake_ctx, user_id="123")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "User already banned."


async def test_unban_user_reports_missing(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = _management(unban_user=AsyncMock(return_value=False))
    _install(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "unban_user", fake_ctx, user_id="123")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "User not found in ban list."


async def test_unban_user_reports_success(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = _management()
    _install(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "unban_user", fake_ctx, user_id="123")

    service.unban_user.assert_awaited_once_with(actor_id=ctx.author.id, user_id=123)
    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "User **123** unbanned."


async def test_list_user_bans_empty(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    _install(fake_bot, _management())
    ctx = _fake(fake_ctx)

    await invoke(cog, "list_user_bans", fake_ctx)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "No users are currently banned."


async def test_list_user_bans_builds_embed(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ban = UserBan(user_id=123, reason="spam", created_at=datetime(2024, 1, 2, 3, 4, tzinfo=UTC))
    _install(fake_bot, _management(list_user_bans=AsyncMock(return_value=[ban])))
    ctx = _fake(fake_ctx)

    await invoke(cog, "list_user_bans", fake_ctx)

    embed = ctx.followup.calls[0][1]["embed"]
    assert embed.title == "Banned Users"
    assert embed.description == "• **123** — spam (banned 2024-01-02 03:04 UTC)"
    assert ctx.followup.calls[0][1]["ephemeral"] is True


async def test_list_user_bans_caps_long_lists(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    bans = [UserBan(user_id=i, reason=None, created_at=datetime(2024, 1, 2, 3, 4, tzinfo=UTC)) for i in range(35)]
    _install(fake_bot, _management(list_user_bans=AsyncMock(return_value=bans)))
    ctx = _fake(fake_ctx)

    await invoke(cog, "list_user_bans", fake_ctx)

    description = ctx.followup.calls[0][1]["embed"].description
    assert description.count("•") == 30
    assert description.endswith("... and 5 more")


async def test_ban_guild_rejects_invalid_id(cog: ManagementCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "ban_guild", fake_ctx, guild_id="nope")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Invalid guild ID."


async def test_ban_guild_reports_duplicate(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = _management(ban_guild=AsyncMock(side_effect=GuildBanAlreadyExistsError()))
    _install(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "ban_guild", fake_ctx, guild_id="456")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Guild already banned."


async def test_ban_guild_leaves_the_guild(
    monkeypatch: pytest.MonkeyPatch,
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = _management()
    _install(fake_bot, service)
    guild = SimpleNamespace(leave=AsyncMock())
    monkeypatch.setattr(fake_bot, "get_guild", lambda _guild_id: guild)

    await invoke(cog, "ban_guild", fake_ctx, guild_id="456")

    service.ban_guild.assert_awaited_once()
    guild.leave.assert_awaited_once()


async def test_unban_guild_reports_missing(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = _management(unban_guild=AsyncMock(return_value=False))
    _install(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "unban_guild", fake_ctx, guild_id="456")

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Guild not found in ban list."


async def test_unban_guild_reports_success(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = _management()
    _install(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "unban_guild", fake_ctx, guild_id="456")

    service.unban_guild.assert_awaited_once_with(actor_id=ctx.author.id, guild_id=456)
    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Guild **456** unbanned."


async def test_list_guild_bans_builds_embed(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ban = GuildBan(guild_id=456, reason=None, created_at=datetime(2024, 5, 6, 7, 8, tzinfo=UTC))
    _install(fake_bot, _management(list_guild_bans=AsyncMock(return_value=[ban])))
    ctx = _fake(fake_ctx)

    await invoke(cog, "list_guild_bans", fake_ctx)

    embed = ctx.followup.calls[0][1]["embed"]
    assert embed.title == "Banned Guilds"
    assert embed.description == "• **456** (banned 2024-05-06 07:08 UTC)"


async def test_bot_settings_opens_panel(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    service = _bot_settings(ensure=AsyncMock(return_value=make_bot_settings(BotStatus.IDLE, "Stored")))
    _install_bot_settings(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "settings_panel", fake_ctx)

    service.ensure.assert_awaited_once_with(fake_bot.settings.bot.status, fake_bot.settings.bot.activity)
    assert ctx.defer_calls == [{"ephemeral": True}]
    assert len(ctx.respond_calls) == 1
    assert ctx.respond_calls[0]["ephemeral"] is True
    view = ctx.respond_calls[0]["view"]
    assert next(option for option in select_after(view, "Status").options if option.default).value == "idle"
    assert "-# Stored" in _container_texts(view)


async def test_bot_settings_reports_load_failure(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    _install_bot_settings(fake_bot, _bot_settings(ensure=AsyncMock(side_effect=RuntimeError("db down"))))
    ctx = _fake(fake_ctx)

    await invoke(cog, "settings_panel", fake_ctx)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Failed to load bot settings."


async def test_bot_settings_status_change_updates_and_applies(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    updated = make_bot_settings(BotStatus.DND, "Stored")
    service = _bot_settings(update=AsyncMock(return_value=updated))
    _install_bot_settings(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "settings_panel", fake_ctx)
    view = ctx.respond_calls[0]["view"]
    select = select_after(view, "Status")
    select._selected_values = ["dnd"]
    select._interaction = SimpleNamespace(data={"values": ["dnd"]})
    interaction = FakeInteraction()

    await select.callback(as_interaction(interaction))

    service.update.assert_awaited_once_with(UpdateBotSettings(status=BotStatus.DND))
    assert cast(Any, fake_bot).presence == [("dnd", "Stored")]
    assert interaction.edit_original[0]["view"] is not None


async def test_bot_settings_activity_change_updates_and_applies(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    updated = make_bot_settings(BotStatus.ONLINE, "New status")
    service = _bot_settings(update=AsyncMock(return_value=updated))
    _install_bot_settings(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "settings_panel", fake_ctx)
    view = ctx.respond_calls[0]["view"]
    button = button_in(view, "Edit status message")
    button_interaction = FakeInteraction()

    await button.callback(as_interaction(button_interaction))
    modal = cast(Any, button_interaction.response.modals[0])
    modal.activity.value = "  New status  "
    modal_interaction = FakeInteraction()

    await modal.callback(as_interaction(modal_interaction))

    service.update.assert_awaited_once_with(UpdateBotSettings(activity="New status"))
    assert cast(Any, fake_bot).presence == [("online", "New status")]
    assert modal_interaction.response.edits[0]["view"] is not None


async def test_bot_settings_activity_can_be_cleared(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    updated = make_bot_settings(BotStatus.ONLINE, None)
    service = _bot_settings(update=AsyncMock(return_value=updated))
    _install_bot_settings(fake_bot, service)
    ctx = _fake(fake_ctx)

    await invoke(cog, "settings_panel", fake_ctx)
    view = ctx.respond_calls[0]["view"]
    button = button_in(view, "Edit status message")
    button_interaction = FakeInteraction()

    await button.callback(as_interaction(button_interaction))
    modal = cast(Any, button_interaction.response.modals[0])
    modal.activity.value = "   "
    modal_interaction = FakeInteraction()

    await modal.callback(as_interaction(modal_interaction))

    service.update.assert_awaited_once_with(UpdateBotSettings(activity=None))
    assert cast(Any, fake_bot).presence == [("online", None)]
    assert modal_interaction.response.edits[0]["view"] is not None


async def test_all_management_commands_require_owner(
    cog: ManagementCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    setattr(fake_ctx, "bot", fake_bot)  # noqa: B010 - ApplicationContext.bot is read-only

    for name in COMMANDS:
        command = getattr(cog, name)
        assert command.name == COMMANDS[name]
        assert len(command.checks) == 1
        with pytest.raises(commands.NotOwner):
            await command.checks[0](fake_ctx)


def test_commands_are_scoped_to_management_guild(fake_bot: SongbirdBot) -> None:
    fake_bot.settings.bot.management_guild_id = 999

    cog = ManagementCog(fake_bot)

    assert [command.guild_ids for command in cog.get_commands()] == [[999]] * len(COMMANDS)
