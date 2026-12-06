"""Server settings cog: permission gate and initial panel."""

from typing import Any, cast
from unittest.mock import AsyncMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.cogs.server_settings import ServerSettingsCog
from songbird.models.server_settings import ServerSettings
from songbird.ui.views.server_settings import ServerSettingsView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx

pytestmark = pytest.mark.discord


def _fake(ctx: discord.ApplicationContext) -> FakeCtx:
    return cast(FakeCtx, ctx)


def _admin_ctx(fake_ctx: discord.ApplicationContext) -> FakeCtx:
    ctx = _fake(fake_ctx)
    cast(Any, ctx.guild).id = 1
    cast(Any, ctx.guild).name = "Test Guild"
    cast(Any, ctx.author).guild_permissions.administrator = True
    return ctx


@pytest.fixture
def cog(fake_bot: SongbirdBot) -> ServerSettingsCog:
    return ServerSettingsCog(fake_bot)


def test_server_settings_is_guild_only_and_admin_default(cog: ServerSettingsCog) -> None:
    assert cog.server_settings.contexts == {discord.InteractionContextType.guild}
    assert cog.server_settings.integration_types == {discord.IntegrationType.guild_install}
    assert cog.server_settings.default_member_permissions == discord.Permissions(administrator=True)


async def test_requires_administrator(
    cog: ServerSettingsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    cast(Any, ctx.author).guild_permissions.administrator = False

    await invoke(cog, "server_settings", fake_ctx)

    assert ctx.respond_calls[0]["args"] == ("You do not have permission to use this command.",)
    assert ctx.defer_calls == []


async def test_requires_guild(
    cog: ServerSettingsCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    setattr(ctx, "guild", None)  # noqa: B010 - fake state reset

    await invoke(cog, "server_settings", fake_ctx)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "This command can only be used in a server."


async def test_requires_bot_membership(
    monkeypatch: pytest.MonkeyPatch,
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    monkeypatch.setattr(fake_bot, "get_guild", lambda _guild_id: None)

    await invoke(cog, "server_settings", fake_ctx)

    assert ctx.respond_calls[0]["args"] == ("This command only works in a server I've been added to.",)


async def test_renders_the_panel(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(return_value=ServerSettings())

    await invoke(cog, "server_settings", fake_ctx)

    service.ensure.assert_awaited_once_with(1)
    assert ctx.defer_calls == [{"ephemeral": True}]
    view = ctx.respond_calls[0]["view"]
    assert isinstance(view, ServerSettingsView)
    select = cast(Any, view.children[1]).children[0]
    assert [option.default for option in select.options] == [True, False, False]
    assert ctx.respond_calls[0]["ephemeral"] is True


async def test_load_failure_is_reported(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(side_effect=RuntimeError("db down"))

    await invoke(cog, "server_settings", fake_ctx)

    assert ctx.last_embed is not None
    assert ctx.last_embed.description == "Failed to load server settings."
