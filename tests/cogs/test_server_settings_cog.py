"""Server settings cog: permission gate and initial panel."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, PropertyMock, patch

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.cogs.server_settings import ServerSettingsCog, validate_auto_roles
from songbird.db.models.registry.guild_settings_ai import UpdateGuildSettingsAI
from songbird.db.models.registry.guild_settings_netwatch import UpdateGuildSettingsNetWatch
from songbird.db.models.registry.guild_settings_roles import UpdateGuildSettingsRoles
from songbird.models.server_settings import AISettings, RolesSettings, ServerSettings
from songbird.ui.custom_components import ChannelSelect, ConfirmView, MultiChannelSelect
from songbird.ui.views.server_settings import AutoRoleSelect, ServerSettingsView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx, make_channel, make_member
from tests.ui.fakes import FakeInteraction, as_interaction, confirm_button, select_after, toggle_in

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


async def _open_category(ctx: FakeCtx, category: str) -> Any:
    select = cast(Any, cast(Any, ctx.respond_calls[0]["view"]).children[1]).children[0]
    select._selected_values = [category]
    select._interaction = SimpleNamespace(data={"values": [category]})
    interaction = FakeInteraction()
    await select.callback(as_interaction(interaction))
    return interaction.response.edits[-1]["view"]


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
    assert [option.default for option in select.options] == [True, False, False, False]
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


def _role(role_id: int, *, position: int = 1, managed: bool = False, default: bool = False) -> Any:
    return SimpleNamespace(
        id=role_id,
        position=position,
        managed=managed,
        mention=f"<@&{role_id}>",
        is_default=lambda: default,
    )


def _role_guild(role_map: dict[int, Any], *, me: Any = None) -> Any:
    return SimpleNamespace(me=me, get_role=lambda role_id: role_map.get(role_id))


def _me(*, manage_roles: bool = True, top_position: int = 10) -> Any:
    return SimpleNamespace(
        guild_permissions=SimpleNamespace(manage_roles=manage_roles),
        top_role=SimpleNamespace(position=top_position),
    )


def test_validate_auto_roles_allows_an_empty_selection() -> None:
    assert validate_auto_roles(_role_guild({}, me=_me()), []) is None


def test_validate_auto_roles_requires_manage_roles() -> None:
    guild = _role_guild({7: _role(7)}, me=_me(manage_roles=False))

    error = validate_auto_roles(guild, [7])

    assert error is not None
    assert "Manage Roles" in error


def test_validate_auto_roles_rejects_roles_above_the_bot() -> None:
    guild = _role_guild({7: _role(7, position=20)}, me=_me(top_position=10))

    error = validate_auto_roles(guild, [7])

    assert error is not None
    assert "<@&7>" in error


def test_validate_auto_roles_rejects_managed_roles() -> None:
    guild = _role_guild({7: _role(7, managed=True)}, me=_me())

    error = validate_auto_roles(guild, [7])

    assert error is not None
    assert "<@&7>" in error


def test_validate_auto_roles_rejects_deleted_roles() -> None:
    guild = _role_guild({}, me=_me())

    error = validate_auto_roles(guild, [7])

    assert error == "Some selected roles no longer exist. Reopen the panel and try again."


def test_validate_auto_roles_accepts_assignable_roles() -> None:
    guild = _role_guild({7: _role(7), 8: _role(8, position=9)}, me=_me(top_position=10))

    assert validate_auto_roles(guild, [7, 8]) is None


async def test_turning_off_keep_roles_requires_confirmation(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    cast(Any, ctx.author).id = 7
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(return_value=ServerSettings(roles=RolesSettings(keep_roles_enabled=True)))
    service.update_roles = AsyncMock(return_value=ServerSettings(roles=RolesSettings(keep_roles_enabled=False)))
    member_roles = cast(Any, fake_bot.services).member_roles
    member_roles.count_for_guild = AsyncMock(return_value=3)

    await invoke(cog, "server_settings", fake_ctx)
    roles_view = await _open_category(ctx, "roles")
    toggle_interaction = FakeInteraction()

    await toggle_in(roles_view, "Keep roles").callback(as_interaction(toggle_interaction))

    member_roles.count_for_guild.assert_awaited_once_with(1)
    confirm = toggle_interaction.followup.messages[-1]["view"]
    assert isinstance(confirm, ConfirmView)

    confirm_interaction = FakeInteraction()
    await confirm_button(confirm).callback(as_interaction(confirm_interaction))

    service.update_roles.assert_awaited_once_with(1, UpdateGuildSettingsRoles(keep_roles_enabled=False))
    member_roles.forget_guild.assert_awaited_once_with(1)
    assert confirm_interaction.deleted_original is True


async def test_ai_toggle_persists_and_rerenders(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    cast(Any, ctx.author).id = 7
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(return_value=ServerSettings())
    service.update_ai = AsyncMock(return_value=ServerSettings(ai=AISettings(mention_enabled=False)))

    await invoke(cog, "server_settings", fake_ctx)
    ai_view = await _open_category(ctx, "ai")
    interaction = FakeInteraction()

    await toggle_in(ai_view, "Mentions").callback(as_interaction(interaction))

    service.update_ai.assert_awaited_once_with(1, UpdateGuildSettingsAI(mention_enabled=False))
    assert interaction.edit_original[-1]["view"] is not None


async def test_log_channel_rejects_missing_permissions(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    cast(Any, ctx.author).id = 7
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(return_value=ServerSettings())
    service.update_netwatch = AsyncMock(return_value=ServerSettings())
    channel = cast(Any, make_channel())
    channel.permissions_for.return_value = SimpleNamespace(
        view_channel=True, send_messages=True, embed_links=False, attach_files=True
    )
    cast(Any, ctx.guild).get_channel.return_value = channel
    cast(Any, ctx.guild).me = make_member()

    await invoke(cog, "server_settings", fake_ctx)
    netwatch_view = await _open_category(ctx, "netwatch")
    select = select_after(netwatch_view, "Member log")
    interaction = FakeInteraction()

    with patch.object(ChannelSelect, "values", new_callable=PropertyMock, return_value=[SimpleNamespace(id=99)]):
        await select.callback(as_interaction(interaction))

    service.update_netwatch.assert_not_awaited()
    assert "Embed Links" in interaction.followup.messages[0]["args"][0]
    assert interaction.edit_original


async def test_ignored_channels_persist_as_a_tuple(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    cast(Any, ctx.author).id = 7
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(return_value=ServerSettings())
    service.update_netwatch = AsyncMock(return_value=ServerSettings())

    await invoke(cog, "server_settings", fake_ctx)
    netwatch_view = await _open_category(ctx, "netwatch")
    select = select_after(netwatch_view, "Ignored message channels")
    channels = [SimpleNamespace(id=5), SimpleNamespace(id=6)]

    with patch.object(MultiChannelSelect, "values", new_callable=PropertyMock, return_value=channels):
        await select.callback(as_interaction(FakeInteraction()))

    service.update_netwatch.assert_awaited_once_with(
        1,
        UpdateGuildSettingsNetWatch(message_log_ignored_channel_ids=(5, 6)),
    )


async def test_auto_roles_reject_unassignable_roles(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    cast(Any, ctx.author).id = 7
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(return_value=ServerSettings())
    service.update_roles = AsyncMock(return_value=ServerSettings())
    role = SimpleNamespace(id=7, position=20, managed=False, mention="<@&7>", is_default=lambda: False)
    cast(Any, ctx.guild).get_role.side_effect = lambda role_id: role if role_id == 7 else None
    cast(Any, ctx.guild).me = SimpleNamespace(
        guild_permissions=SimpleNamespace(manage_roles=True),
        top_role=SimpleNamespace(position=10),
    )

    await invoke(cog, "server_settings", fake_ctx)
    roles_view = await _open_category(ctx, "roles")
    select = select_after(roles_view, "Auto-roles")
    interaction = FakeInteraction()

    with patch.object(AutoRoleSelect, "values", new_callable=PropertyMock, return_value=[role]):
        await select.callback(as_interaction(interaction))

    service.update_roles.assert_not_awaited()
    assert "<@&7>" in interaction.followup.messages[0]["args"][0]


async def test_keep_roles_count_failure_is_reported(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    cast(Any, ctx.author).id = 7
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(return_value=ServerSettings(roles=RolesSettings(keep_roles_enabled=True)))
    member_roles = cast(Any, fake_bot.services).member_roles
    member_roles.count_for_guild = AsyncMock(side_effect=RuntimeError("db down"))

    await invoke(cog, "server_settings", fake_ctx)
    roles_view = await _open_category(ctx, "roles")
    interaction = FakeInteraction()

    await toggle_in(roles_view, "Keep roles").callback(as_interaction(interaction))

    assert interaction.followup.messages[0]["args"] == ("Failed to load stored role snapshots.",)


async def test_keep_roles_confirm_failure_is_reported(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    cast(Any, ctx.author).id = 7
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(return_value=ServerSettings(roles=RolesSettings(keep_roles_enabled=True)))
    service.update_roles = AsyncMock(side_effect=RuntimeError("db down"))
    member_roles = cast(Any, fake_bot.services).member_roles
    member_roles.count_for_guild = AsyncMock(return_value=3)

    await invoke(cog, "server_settings", fake_ctx)
    roles_view = await _open_category(ctx, "roles")
    toggle_interaction = FakeInteraction()
    await toggle_in(roles_view, "Keep roles").callback(as_interaction(toggle_interaction))
    confirm = toggle_interaction.followup.messages[-1]["view"]
    confirm_interaction = FakeInteraction()

    await confirm_button(confirm).callback(as_interaction(confirm_interaction))

    assert confirm_interaction.followup.messages[0]["args"] == ("Failed to turn off role keeping.",)


async def test_keep_roles_forget_failure_is_reported(
    cog: ServerSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _admin_ctx(fake_ctx)
    cast(Any, ctx.author).id = 7
    service = cast(Any, fake_bot.services).server_settings
    service.ensure = AsyncMock(return_value=ServerSettings(roles=RolesSettings(keep_roles_enabled=True)))
    service.update_roles = AsyncMock(return_value=ServerSettings(roles=RolesSettings(keep_roles_enabled=False)))
    member_roles = cast(Any, fake_bot.services).member_roles
    member_roles.count_for_guild = AsyncMock(return_value=3)
    member_roles.forget_guild = AsyncMock(side_effect=RuntimeError("db down"))

    await invoke(cog, "server_settings", fake_ctx)
    roles_view = await _open_category(ctx, "roles")
    toggle_interaction = FakeInteraction()
    await toggle_in(roles_view, "Keep roles").callback(as_interaction(toggle_interaction))
    confirm = toggle_interaction.followup.messages[-1]["view"]
    confirm_interaction = FakeInteraction()

    await confirm_button(confirm).callback(as_interaction(confirm_interaction))

    assert "could not be deleted" in confirm_interaction.followup.messages[0]["args"][0]
    assert toggle_interaction.edit_original[-1]["view"] is not None
