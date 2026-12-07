"""Server settings panel rendering and component callbacks."""

from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest

from songbird.models.server_settings import AISettings, LoggingSettings, RolesSettings, ServerSettings
from songbird.ui.views.server_settings import ServerSettingsView, SettingsCategory
from tests.ui.fakes import FakeInteraction, as_interaction

pytestmark = pytest.mark.discord


def _container(view: object) -> Any:
    return cast(Any, view).children[0]


async def _noop(*_args: Any) -> None:
    return None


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
        "on_change_ai": _noop,
        "on_change_log_channel": _noop,
        "on_change_ignored_channels": _noop,
        "on_change_auto_roles": _noop,
        "on_change_keep_roles": _noop,
        "on_select_category": _noop,
    }
    values.update(overrides)
    return ServerSettingsView(settings or ServerSettings(), category, **values)


async def test_ai_category_shows_both_toggles_on_by_default() -> None:
    items = _container(_view()).items[2:]

    assert items[0].content == "**AI chat**"
    assert items[1].items[0].content.startswith("**Mentions**")
    assert items[1].accessory.label == "On"
    assert items[1].accessory.style is discord.ButtonStyle.success
    assert items[2].items[0].content.startswith("**Replies**")
    assert items[2].accessory.label == "On"


async def test_ai_category_shows_off_state() -> None:
    settings = ServerSettings(ai=AISettings(mention_enabled=False, reply_enabled=False))
    items = _container(_view(settings)).items[2:]

    assert items[1].accessory.label == "Off"
    assert items[1].accessory.style is discord.ButtonStyle.danger


async def test_logging_category_shows_channel_and_ignore_pickers() -> None:
    settings = ServerSettings(
        logging=LoggingSettings(
            member_log_channel_id=1,
            message_log_channel_id=2,
            voice_log_channel_id=None,
            message_log_ignored_channel_ids=[5],
            voice_log_ignored_channel_ids=[6, 7],
        )
    )
    items = _container(_view(settings, SettingsCategory.LOGGING)).items[2:]

    channel_defaults = [
        items[index].children[0].default_values[0].id if items[index].children[0].default_values else None for index in (1, 3, 7)
    ]
    ignored_message = [value.id for value in items[5].children[0].default_values]
    ignored_voice = [value.id for value in items[9].children[0].default_values]

    assert channel_defaults == [1, 2, None]
    assert ignored_message == [5]
    assert ignored_voice == [6, 7]


async def test_deleted_channels_are_dropped_from_ignore_defaults() -> None:
    settings = ServerSettings(
        logging=LoggingSettings(
            message_log_ignored_channel_ids=[5, 6],
            voice_log_ignored_channel_ids=[],
        )
    )
    items = _container(_view(settings, SettingsCategory.LOGGING, guild=_guild(missing_channels=(6,), me=_me()))).items[2:]

    ignored_message = [value.id for value in items[5].children[0].default_values]

    assert ignored_message == [5]


async def test_category_select_lists_all_categories() -> None:
    select = cast(Any, _view().children[1]).children[0]

    assert [option.value for option in select.options] == ["overview", "ai", "logging", "roles"]
    assert [option.default for option in select.options] == [False, True, False, False]


async def test_overview_shows_current_state() -> None:
    settings = ServerSettings(
        ai=AISettings(mention_enabled=True, reply_enabled=False),
        logging=LoggingSettings(
            member_log_channel_id=1,
            message_log_channel_id=2,
            voice_log_channel_id=None,
            message_log_ignored_channel_ids=[5],
        ),
        roles=RolesSettings(auto_role_ids=[7, 8]),
    )
    items = _container(_view(settings, SettingsCategory.OVERVIEW)).items[2:]

    assert "Mentions: On" in items[0].content
    assert "Replies: Off" in items[0].content
    assert "Member: <#1>" in items[1].content
    assert "Messages: <#2>" in items[1].content
    assert "Voice: Not set" in items[1].content
    assert "Ignored: 1 message, 0 voice" in items[1].content
    assert "Auto-roles: 2 configured" in items[2].content
    assert "Keep roles: Off" in items[2].content


async def test_roles_category_shows_selected_roles() -> None:
    settings = ServerSettings(roles=RolesSettings(auto_role_ids=[7, 8]))
    guild = _guild(roles=(_role(7), _role(8)), me=_me())
    items = _container(_view(settings, SettingsCategory.ROLES, guild=guild)).items[2:]

    defaults = [value.id for value in items[1].children[0].default_values]

    assert defaults == [7, 8]
    assert "Applies to members who join" in items[-1].content


async def test_roles_category_warns_about_unassignable_roles() -> None:
    settings = ServerSettings(roles=RolesSettings(auto_role_ids=[7, 8]))
    guild = _guild(
        roles=(_role(7, position=1), _role(8, position=20, managed=True)),
        me=_me(top_position=10),
    )
    items = _container(_view(settings, SettingsCategory.ROLES, guild=guild)).items[2:]

    warning = next(item for item in items if "cannot assign" in getattr(item, "content", ""))

    assert "<@&8>" in warning.content
    assert "<@&7>" not in warning.content


async def test_roles_category_filters_deleted_roles() -> None:
    settings = ServerSettings(roles=RolesSettings(auto_role_ids=[7, 8]))
    guild = _guild(roles=(_role(7),), me=_me())
    items = _container(_view(settings, SettingsCategory.ROLES, guild=guild)).items[2:]

    defaults = [value.id for value in items[1].children[0].default_values]

    assert defaults == [7]


async def test_keep_roles_toggle_reports_the_inverse() -> None:
    calls: list[bool] = []

    async def on_change_keep_roles(_interaction: discord.Interaction, value: bool) -> None:
        calls.append(value)

    settings = ServerSettings(roles=RolesSettings(keep_roles_enabled=False))
    items = _container(_view(settings, SettingsCategory.ROLES, on_change_keep_roles=on_change_keep_roles)).items[2:]
    toggle = items[2].accessory

    await toggle.callback(as_interaction(FakeInteraction()))

    assert calls == [True]


async def test_toggle_button_reports_the_inverse() -> None:
    calls: list[tuple[str, bool]] = []

    async def on_change_ai(_interaction: discord.Interaction, field: str, value: bool) -> None:
        calls.append((field, value))

    items = _container(_view(on_change_ai=on_change_ai)).items[2:]
    button = items[1].accessory

    await button.callback(as_interaction(FakeInteraction()))

    assert calls == [("mention_enabled", False)]


async def test_toggle_button_ignores_other_users() -> None:
    calls: list[tuple[str, bool]] = []

    async def on_change_ai(_interaction: discord.Interaction, field: str, value: bool) -> None:
        calls.append((field, value))

    items = _container(_view(on_change_ai=on_change_ai)).items[2:]
    button = items[1].accessory

    await button.callback(as_interaction(FakeInteraction(permitted=False)))

    assert calls == []


async def test_channel_select_reports_the_channel() -> None:
    calls: list[tuple[str, int | None]] = []

    async def on_change_log_channel(_interaction: discord.Interaction, field: str, channel_id: int | None) -> None:
        calls.append((field, channel_id))

    items = _container(_view(category=SettingsCategory.LOGGING, on_change_log_channel=on_change_log_channel)).items[2:]
    select = items[1].children[0]

    await select._on_change(as_interaction(FakeInteraction()), 99)

    assert calls == [("member_log_channel_id", 99)]


async def test_ignored_channel_select_reports_the_field_and_channels() -> None:
    calls: list[tuple[str, list[int]]] = []

    async def on_change_ignored_channels(_interaction: discord.Interaction, field: str, channel_ids: list[int]) -> None:
        calls.append((field, channel_ids))

    items = _container(_view(category=SettingsCategory.LOGGING, on_change_ignored_channels=on_change_ignored_channels)).items[2:]
    select = items[5].children[0]

    await select._on_change(as_interaction(FakeInteraction()), [5, 6])

    assert calls == [("message_log_ignored_channel_ids", [5, 6])]


async def test_category_select_reports_the_category() -> None:
    calls: list[SettingsCategory] = []

    async def on_select_category(_interaction: discord.Interaction, category: SettingsCategory) -> None:
        calls.append(category)

    select = cast(Any, _view(on_select_category=on_select_category).children[1]).children[0]
    select._selected_values = ["logging"]
    select._interaction = SimpleNamespace(data={"values": ["logging"]})

    await select.callback(as_interaction(FakeInteraction()))

    assert calls == [SettingsCategory.LOGGING]
