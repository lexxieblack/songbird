"""Blackwall views: panel rendering, action buttons and log output."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import discord
import pytest
from discord.ui import ActionRow, MediaGallery, Separator

from songbird.config import Settings
from songbird.db.models.management.blackwall import BlackwallPunishment
from songbird.ui.views.blackwall import buttons
from songbird.ui.views.blackwall.__main__ import BlackwallView, RolesSelect
from songbird.ui.views.blackwall.default_warning import BlackwallDefaultWarningView
from songbird.ui.views.blackwall.log import BlackwallLogView
from tests.support.discord import make_guild
from tests.ui.fakes import FakeInteraction, as_interaction, container_of, noop, select_after

pytestmark = pytest.mark.discord


def _default_warning_button(view: Any) -> Any:
    row = next(
        item
        for item in container_of(view).items
        if isinstance(item, ActionRow) and getattr(item.children[0], "label", None) == "Default Message"
    )
    return row.children[0]


def _guild() -> Any:
    guild: Any = make_guild()
    guild.get_role.side_effect = lambda role_id: SimpleNamespace(id=role_id)
    return guild


def _blackwall_view(settings: Settings, **overrides: Any) -> BlackwallView:
    values: dict[str, Any] = {
        "channel_id": None,
        "log_channel_id": None,
        "roles": [],
        "banned_count": 0,
        "punishment": BlackwallPunishment.BAN,
        "on_change_channel": noop,
        "on_change_log_channel": noop,
        "on_change_roles": noop,
        "on_change_punishment": noop,
        "settings": settings,
        "guild": _guild(),
    }
    return BlackwallView(**{**values, **overrides})


async def test_panel_shows_unset_state(settings: Settings) -> None:
    view = _blackwall_view(settings)

    assert container_of(view).items[0].items[1].content == "Triggered 0 times"
    assert select_after(view, "Blackwall Channel").placeholder == "Select channel"
    assert select_after(view, "Blackwall Channel").default_values == []
    assert select_after(view, "Log Channel").default_values == []
    assert select_after(view, "Whitelisted Roles").default_values == []
    punishment = select_after(view, "Punishment")
    assert [option.default for option in punishment.options] == [False, False, False, True]
    default_button = _default_warning_button(view)
    assert default_button.label == "Default Message"
    assert default_button.disabled is True


async def test_panel_shows_configured_state(settings: Settings) -> None:
    view = _blackwall_view(settings, channel_id=5, log_channel_id=6, roles=[1, 2], banned_count=None)

    assert [value.id for value in select_after(view, "Blackwall Channel").default_values] == [5]
    assert [value.id for value in select_after(view, "Log Channel").default_values] == [6]
    assert [value.id for value in select_after(view, "Whitelisted Roles").default_values] == [1, 2]
    assert _default_warning_button(view).disabled is False


async def test_panel_includes_gallery_when_configured(settings: Settings) -> None:
    configured = settings.model_copy(
        update={"blackwall": settings.blackwall.model_copy(update={"image_url": "https://example.com/image.png"})}
    )

    items = container_of(_blackwall_view(configured)).items

    assert any(isinstance(item, MediaGallery) for item in items)
    assert any(isinstance(item, Separator) for item in items)


async def test_default_warning_without_image() -> None:
    container = container_of(BlackwallDefaultWarningView(None))

    assert len(container.items) == 6
    assert container.items[0].content == "### [WARNING] UNAUTHORIZED DATA STREAM DETECTED."


async def test_default_warning_with_image() -> None:
    container = container_of(BlackwallDefaultWarningView("https://example.com/warning.png"))

    assert isinstance(container.items[0], MediaGallery)
    assert len(container.items) == 8


async def test_punishment_select_lists_all_options(settings: Settings) -> None:
    select = select_after(_blackwall_view(settings), "Punishment")

    assert [option.value for option in select.options] == [punishment.value for punishment in BlackwallPunishment]


async def test_roles_select_reports_whitelisted_roles(settings: Settings) -> None:
    calls: list[list[int]] = []

    async def on_change(_interaction: discord.Interaction, role_ids: list[int]) -> None:
        calls.append(role_ids)

    select = select_after(_blackwall_view(settings, on_change_roles=on_change), "Whitelisted Roles")
    roles = [SimpleNamespace(id=1), SimpleNamespace(id=2)]

    with patch.object(RolesSelect, "values", new_callable=PropertyMock, return_value=roles):
        await select.callback(as_interaction(FakeInteraction()))

    assert calls == [[1, 2]]


async def test_punishment_select_reports_choice(settings: Settings) -> None:
    calls: list[BlackwallPunishment] = []

    async def on_change(_interaction: discord.Interaction, punishment: BlackwallPunishment) -> None:
        calls.append(punishment)

    select = select_after(_blackwall_view(settings, on_change_punishment=on_change), "Punishment")
    select._selected_values = ["kick"]
    select._interaction = SimpleNamespace(data={"values": ["kick"]})

    await select.callback(as_interaction(FakeInteraction()))

    assert calls == [BlackwallPunishment.KICK]


async def test_punishment_select_ignores_others(settings: Settings) -> None:
    calls: list[BlackwallPunishment] = []

    async def on_change(_interaction: discord.Interaction, punishment: BlackwallPunishment) -> None:
        calls.append(punishment)

    select = select_after(_blackwall_view(settings, on_change_punishment=on_change), "Punishment")
    select._selected_values = ["kick"]
    select._interaction = SimpleNamespace(data={"values": ["kick"]})

    await select.callback(as_interaction(FakeInteraction(permitted=False)))

    assert calls == []


async def test_action_button_runs_action_for_author() -> None:
    calls: list[int] = []

    async def action(_interaction: discord.Interaction) -> None:
        calls.append(1)

    button = buttons.ActionButton("Do", discord.ButtonStyle.primary, action)

    await button.callback(as_interaction(FakeInteraction()))

    assert calls == [1]


async def test_action_button_ignores_others() -> None:
    calls: list[int] = []

    async def action(_interaction: discord.Interaction) -> None:
        calls.append(1)

    button = buttons.ActionButton("Do", discord.ButtonStyle.primary, action)

    await button.callback(as_interaction(FakeInteraction(permitted=False)))

    assert calls == []


async def test_default_message_requires_channel() -> None:
    row = buttons.ButtonRow(None, None)
    interaction = FakeInteraction()

    await row.children[0].callback(as_interaction(interaction))

    assert interaction.followup.messages == [{"args": ("No blackwall channel is set.",), "ephemeral": True}]


async def test_default_message_reports_missing_channel_object() -> None:
    row = buttons.ButtonRow(None, 5)
    interaction = FakeInteraction()

    await row.children[0].callback(as_interaction(interaction))

    assert interaction.followup.messages == [{"args": ("The configured blackwall channel is unavailable.",), "ephemeral": True}]


async def test_default_message_posts_warning_to_channel() -> None:
    channel = MagicMock(spec=discord.TextChannel)
    channel.send = AsyncMock()
    interaction = FakeInteraction()
    interaction.client = SimpleNamespace(get_channel=lambda _channel_id: channel)
    row = buttons.ButtonRow("https://example.com/warning.png", 5)

    await row.children[0].callback(as_interaction(interaction))

    channel.send.assert_awaited_once()
    send_call = channel.send.await_args
    assert send_call is not None
    sent = send_call.kwargs
    assert isinstance(sent["view"], BlackwallDefaultWarningView)
    assert sent["allowed_mentions"].everyone is False
    assert interaction.followup.messages == [{"args": ("Warning posted to <#5>.",), "ephemeral": True}]


def _member() -> discord.Member:
    now = datetime.now(UTC)
    roles = [
        SimpleNamespace(id=1, mention="<@&1>", is_default=lambda: False),
        SimpleNamespace(id=2, mention="<@&2>", is_default=lambda: False),
    ]
    fake = SimpleNamespace(
        mention="<@99>",
        name="tester",
        display_avatar=SimpleNamespace(url="https://example.com/avatar.png"),
        created_at=now - timedelta(days=3),
        joined_at=now - timedelta(days=2),
        roles=roles,
        guild=SimpleNamespace(id=99),
    )
    return cast(discord.Member, fake)


def _log_message(content: str = "hello", attachments: list[Any] | None = None) -> discord.Message:
    return cast(discord.Message, SimpleNamespace(content=content, attachments=attachments or []))


async def test_log_view_includes_member_details_and_message() -> None:
    attachment = SimpleNamespace(filename="a*b.txt")
    items = container_of(BlackwallLogView(_member(), _log_message("hi there", [attachment]))).items

    assert items[0].items[0].content == "## Blackwall Trigger"
    assert items[0].items[1].content == "**User:** <@99>"
    assert items[1].content.startswith("**Account Age:** ")
    assert items[2].content.startswith("**Joined Server:** ")
    assert items[3].content == "**Roles:** <@&1>, <@&2>"
    assert "**Message:**" in items[5].content
    assert items[6].content == "**Attachments:**\n- a\\*b.txt"


async def test_log_view_truncates_long_message() -> None:
    items = container_of(BlackwallLogView(_member(), _log_message("x" * 5000))).items

    message_item = next(item for item in items if "**Message:**" in getattr(item, "content", ""))
    assert len(message_item.content) < 4000
    assert message_item.content.endswith("```")


async def test_log_view_neutralizes_user_code_fences() -> None:
    items = container_of(BlackwallLogView(_member(), _log_message("```python\nprint(1)\n```"))).items

    message_item = next(item for item in items if "**Message:**" in getattr(item, "content", ""))
    # The outer wrapper is the only intact run of three backticks left.
    assert message_item.content.count("```") == 2


async def test_log_view_caps_the_role_list() -> None:
    roles = [SimpleNamespace(id=index, mention=f"<@&{index}>", is_default=lambda: False) for index in range(1, 31)]
    member = cast(discord.Member, SimpleNamespace(**{**vars(_member()), "roles": roles}))

    items = container_of(BlackwallLogView(member, _log_message("hi"))).items

    roles_item = next(item for item in items if "**Roles:**" in getattr(item, "content", ""))
    assert "and 15 more" in roles_item.content


async def test_log_view_skips_empty_message_and_missing_join_date() -> None:
    member = _member()
    member = cast(discord.Member, SimpleNamespace(**{**vars(member), "joined_at": None, "roles": [SimpleNamespace(id=2)]}))
    items = container_of(BlackwallLogView(member, _log_message("   "))).items

    contents = [getattr(item, "content", "") for item in items]
    assert not any("**Message:**" in content for content in contents)
    assert not any("**Joined Server:**" in content for content in contents)
    assert not any("**Roles:**" in content for content in contents)
