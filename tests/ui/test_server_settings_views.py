"""Server settings panel rendering and component callbacks."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import PropertyMock, patch

import discord
import pytest
from discord.ui import TextDisplay

from songbird.models.server_settings import AISettings, NetWatchSettings, RolesSettings, ServerSettings
from songbird.ui.custom_components import ChannelSelect, MultiChannelSelect
from songbird.ui.views.server_settings import AutoRoleSelect, ServerSettingsView, SettingsCategory
from tests.ui.fakes import FakeInteraction, as_interaction, container_of, noop, select_after, toggle_in

pytestmark = pytest.mark.discord


def _texts(view: Any) -> list[str]:
    return [item.content for item in container_of(view).items if isinstance(item, TextDisplay)]


def _category_select(view: Any) -> Any:
    """The category row below the panel container."""
    return cast(Any, view).children[1].children[0]


def _guild(
    *,
    name: str = "Test Guild",
    missing_channels: tuple[int, ...] = (),
    roles: tuple[Any, ...] = (),
    me: Any = None,
) -> Any:
    role_map = {role.id: role for role in roles}

    def channel(channel_id: int) -> Any:
        return None if channel_id in missing_channels else SimpleNamespace(id=channel_id)

    return SimpleNamespace(
        name=name,
        me=me,
        get_channel=channel,
        get_channel_or_thread=channel,
        get_role=lambda role_id: role_map.get(role_id),
    )


def _role(role_id: int, *, position: int = 1, managed: bool = False, is_default: bool = False) -> Any:
    return SimpleNamespace(
        id=role_id,
        position=position,
        managed=managed,
        mention=f"<@&{role_id}>",
        is_default=lambda: is_default,
    )


def _me(top_position: int = 10) -> Any:
    return SimpleNamespace(
        top_role=SimpleNamespace(position=top_position),
        guild_permissions=SimpleNamespace(manage_roles=True),
    )


def _view(
    settings: ServerSettings | None = None,
    category: SettingsCategory = SettingsCategory.AI,
    guild: Any = None,
    **overrides: Any,
) -> ServerSettingsView:
    values: dict[str, Any] = {
        "guild": guild or _guild(me=_me()),
        "on_change_ai": noop,
        "on_change_log_channel": noop,
        "on_change_ignored_channels": noop,
        "on_change_auto_roles": noop,
        "on_change_keep_roles": noop,
        "on_select_category": noop,
    }
    values.update(overrides)
    return ServerSettingsView(settings or ServerSettings(), category, **values)


async def test_ai_category_shows_both_toggles_on_by_default() -> None:
    view = _view()

    assert "**AI chat**" in _texts(view)
    assert toggle_in(view, "Mentions").label == "On"
    assert toggle_in(view, "Mentions").style is discord.ButtonStyle.success
    assert toggle_in(view, "Replies").label == "On"


async def test_ai_category_shows_off_state() -> None:
    settings = ServerSettings(ai=AISettings(mention_enabled=False, reply_enabled=False))
    mentions = toggle_in(_view(settings), "Mentions")

    assert mentions.label == "Off"
    assert mentions.style is discord.ButtonStyle.danger


async def test_netwatch_category_shows_channel_and_ignore_pickers() -> None:
    settings = ServerSettings(
        netwatch=NetWatchSettings(
            member_log_channel_id=1,
            message_log_channel_id=2,
            voice_log_channel_id=None,
            message_log_ignored_channel_ids=[5],
            voice_log_ignored_channel_ids=[6, 7],
        )
    )
    view = _view(settings, SettingsCategory.NETWATCH)

    channel_defaults = [
        select.default_values[0].id if select.default_values else None
        for select in (select_after(view, "Member log"), select_after(view, "Message log"), select_after(view, "Voice log"))
    ]
    ignored_message = [value.id for value in select_after(view, "Ignored message channels").default_values]
    ignored_voice = [value.id for value in select_after(view, "Ignored voice channels").default_values]

    assert channel_defaults == [1, 2, None]
    assert ignored_message == [5]
    assert ignored_voice == [6, 7]


async def test_deleted_channels_are_dropped_from_ignore_defaults() -> None:
    settings = ServerSettings(
        netwatch=NetWatchSettings(
            message_log_ignored_channel_ids=[5, 6],
            voice_log_ignored_channel_ids=[],
        )
    )
    view = _view(settings, SettingsCategory.NETWATCH, guild=_guild(missing_channels=(6,), me=_me()))

    ignored_message = [value.id for value in select_after(view, "Ignored message channels").default_values]

    assert ignored_message == [5]


async def test_category_select_lists_all_categories() -> None:
    select = _category_select(_view())

    assert [option.value for option in select.options] == ["overview", "ai", "netwatch", "roles"]
    assert [option.default for option in select.options] == [False, True, False, False]


async def test_overview_shows_current_state() -> None:
    settings = ServerSettings(
        ai=AISettings(mention_enabled=True, reply_enabled=False),
        netwatch=NetWatchSettings(
            member_log_channel_id=1,
            message_log_channel_id=2,
            voice_log_channel_id=None,
            message_log_ignored_channel_ids=[5],
        ),
        roles=RolesSettings(auto_role_ids=[7, 8]),
    )
    texts = _texts(_view(settings, SettingsCategory.OVERVIEW))

    assert "Mentions: On" in texts[0]
    assert "Replies: Off" in texts[0]
    assert "Member: <#1>" in texts[1]
    assert "Messages: <#2>" in texts[1]
    assert "Voice: Not set" in texts[1]
    assert "Ignored: 1 message, 0 voice" in texts[1]
    assert "Auto-roles: 2 configured" in texts[2]
    assert "Keep roles: Off" in texts[2]


async def test_roles_category_shows_selected_roles() -> None:
    settings = ServerSettings(roles=RolesSettings(auto_role_ids=[7, 8]))
    guild = _guild(roles=(_role(7), _role(8)), me=_me())
    view = _view(settings, SettingsCategory.ROLES, guild=guild)

    defaults = [value.id for value in select_after(view, "Auto-roles").default_values]

    assert defaults == [7, 8]
    assert "Applies to members who join" in _texts(view)[-1]


async def test_roles_category_warns_about_unassignable_roles() -> None:
    settings = ServerSettings(roles=RolesSettings(auto_role_ids=[7, 8]))
    guild = _guild(
        roles=(_role(7, position=1), _role(8, position=20, managed=True)),
        me=_me(top_position=10),
    )
    view = _view(settings, SettingsCategory.ROLES, guild=guild)

    warning = next(text for text in _texts(view) if "cannot assign" in text)

    assert "<@&8>" in warning
    assert "<@&7>" not in warning


async def test_roles_category_filters_deleted_roles() -> None:
    settings = ServerSettings(roles=RolesSettings(auto_role_ids=[7, 8]))
    guild = _guild(roles=(_role(7),), me=_me())
    view = _view(settings, SettingsCategory.ROLES, guild=guild)

    defaults = [value.id for value in select_after(view, "Auto-roles").default_values]

    assert defaults == [7]


async def test_keep_roles_toggle_reports_the_inverse() -> None:
    calls: list[bool] = []

    async def on_change_keep_roles(_interaction: discord.Interaction, value: bool) -> None:
        calls.append(value)

    settings = ServerSettings(roles=RolesSettings(keep_roles_enabled=False))
    toggle = toggle_in(_view(settings, SettingsCategory.ROLES, on_change_keep_roles=on_change_keep_roles), "Keep roles")

    await toggle.callback(as_interaction(FakeInteraction()))

    assert calls == [True]


async def test_toggle_button_reports_the_inverse() -> None:
    calls: list[tuple[str, bool]] = []

    async def on_change_ai(_interaction: discord.Interaction, field: str, value: bool) -> None:
        calls.append((field, value))

    toggle = toggle_in(_view(on_change_ai=on_change_ai), "Mentions")

    await toggle.callback(as_interaction(FakeInteraction()))

    assert calls == [("mention_enabled", False)]


async def test_toggle_button_ignores_other_users() -> None:
    calls: list[tuple[str, bool]] = []

    async def on_change_ai(_interaction: discord.Interaction, field: str, value: bool) -> None:
        calls.append((field, value))

    toggle = toggle_in(_view(on_change_ai=on_change_ai), "Mentions")

    await toggle.callback(as_interaction(FakeInteraction(permitted=False)))

    assert calls == []


@pytest.mark.parametrize("permitted", [True, False])
async def test_channel_select_callback_reports_the_channel(permitted: bool) -> None:
    calls: list[tuple[str, int | None]] = []

    async def on_change_log_channel(_interaction: discord.Interaction, field: str, channel_id: int | None) -> None:
        calls.append((field, channel_id))

    select = select_after(_view(category=SettingsCategory.NETWATCH, on_change_log_channel=on_change_log_channel), "Member log")

    with patch.object(ChannelSelect, "values", new_callable=PropertyMock, return_value=[SimpleNamespace(id=99)]):
        await select.callback(as_interaction(FakeInteraction(permitted=permitted)))

    assert calls == ([("member_log_channel_id", 99)] if permitted else [])


@pytest.mark.parametrize("permitted", [True, False])
async def test_multi_channel_select_callback_reports_the_channels(permitted: bool) -> None:
    calls: list[tuple[str, list[int]]] = []

    async def on_change_ignored_channels(_interaction: discord.Interaction, field: str, channel_ids: list[int]) -> None:
        calls.append((field, channel_ids))

    view = _view(category=SettingsCategory.NETWATCH, on_change_ignored_channels=on_change_ignored_channels)
    select = select_after(view, "Ignored message channels")
    channels = [SimpleNamespace(id=5), SimpleNamespace(id=6)]

    with patch.object(MultiChannelSelect, "values", new_callable=PropertyMock, return_value=channels):
        await select.callback(as_interaction(FakeInteraction(permitted=permitted)))

    assert calls == ([("message_log_ignored_channel_ids", [5, 6])] if permitted else [])


async def test_auto_role_select_reports_selected_role_ids() -> None:
    calls: list[list[int]] = []

    async def on_change_auto_roles(_interaction: discord.Interaction, role_ids: list[int]) -> None:
        calls.append(role_ids)

    view = _view(category=SettingsCategory.ROLES, on_change_auto_roles=on_change_auto_roles)
    select = select_after(view, "Auto-roles")
    roles = [SimpleNamespace(id=7), SimpleNamespace(id=8)]

    with patch.object(AutoRoleSelect, "values", new_callable=PropertyMock, return_value=roles):
        await select.callback(as_interaction(FakeInteraction()))

    assert calls == [[7, 8]]


async def test_category_select_reports_the_category() -> None:
    calls: list[SettingsCategory] = []

    async def on_select_category(_interaction: discord.Interaction, category: SettingsCategory) -> None:
        calls.append(category)

    select = _category_select(_view(on_select_category=on_select_category))
    select._selected_values = ["netwatch"]
    select._interaction = SimpleNamespace(data={"values": ["netwatch"]})

    await select.callback(as_interaction(FakeInteraction()))

    assert calls == [SettingsCategory.NETWATCH]


async def test_category_select_ignores_other_users() -> None:
    calls: list[SettingsCategory] = []

    async def on_select_category(_interaction: discord.Interaction, category: SettingsCategory) -> None:
        calls.append(category)

    select = _category_select(_view(on_select_category=on_select_category))
    select._selected_values = ["netwatch"]
    select._interaction = SimpleNamespace(data={"values": ["netwatch"]})

    await select.callback(as_interaction(FakeInteraction(permitted=False)))

    assert calls == []
