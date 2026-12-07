from collections.abc import Awaitable, Callable, Sequence
from enum import StrEnum
from typing import Any

from discord import ChannelType, ComponentType, Guild, Interaction, Role, SelectDefaultValue, SelectDefaultValueType, SelectOption
from discord.ui import ActionRow, DesignerView, Select, TextDisplay

from songbird.models.server_settings import ServerSettings
from songbird.ui.custom_components import (
    MAX_SELECT_VALUES,
    ChannelSelect,
    MultiChannelSelect,
    generate_container,
    toggle_section,
)
from songbird.utils.permissions import can_interact


class SettingsCategory(StrEnum):
    OVERVIEW = "overview"
    AI = "ai"
    LOGGING = "logging"
    ROLES = "roles"


_CATEGORY_META: dict[SettingsCategory, tuple[str, str, str]] = {
    SettingsCategory.OVERVIEW: ("Overview", "🏠", "Current configuration"),
    SettingsCategory.AI: ("AI", "🤖", "Passive chat behaviour"),
    SettingsCategory.LOGGING: ("Logging", "🛡️", "Member, message, and voice logs"),
    SettingsCategory.ROLES: ("Roles", "🎭", "Roles for new members"),
}


def _on_off(enabled: bool) -> str:
    return "On" if enabled else "Off"


def _channel(channel_id: int | None) -> str:
    return f"<#{channel_id}>" if channel_id is not None else "Not set"


_LOG_CHANNEL_TYPES = [
    ChannelType.text,
    ChannelType.news,
    ChannelType.public_thread,
    ChannelType.private_thread,
    ChannelType.news_thread,
]

_MESSAGE_IGNORE_CHANNEL_TYPES = _LOG_CHANNEL_TYPES
_VOICE_IGNORE_CHANNEL_TYPES = [ChannelType.voice, ChannelType.stage_voice]


def _existing_channel_ids(guild: Guild, channel_ids: Sequence[int]) -> list[int]:
    """Drop IDs of channels deleted while the bot was offline; Discord rejects stale defaults."""
    return [
        channel_id
        for channel_id in channel_ids
        if guild.get_channel(channel_id) is not None or guild.get_channel_or_thread(channel_id) is not None
    ]


def _existing_roles(guild: Guild, role_ids: Sequence[int]) -> list[Role]:
    return [role for role_id in role_ids if (role := guild.get_role(role_id)) is not None]


def _unassignable_roles(guild: Guild, role_ids: Sequence[int]) -> list[Role]:
    """Saved roles the bot can no longer assign, so the panel can warn before the next join."""
    me = guild.me
    roles = []
    for role_id in role_ids:
        role = guild.get_role(role_id)
        if role is None:
            continue
        if role.is_default() or role.managed or me is None or role.position >= me.top_role.position:
            roles.append(role)
    return roles


class SettingsCategorySelect(Select[Any]):
    def __init__(
        self,
        current: SettingsCategory,
        on_select: Callable[[Interaction, SettingsCategory], Awaitable[None]],
        *,
        author_id: int | None = None,
    ) -> None:
        super().__init__(
            placeholder="Select a category",
            min_values=1,
            max_values=1,
            options=[
                SelectOption(
                    label=label,
                    value=category.value,
                    description=description,
                    emoji=emoji,
                    default=category is current,
                )
                for category, (label, emoji, description) in _CATEGORY_META.items()
            ],
        )
        self._on_select = on_select
        self._author_id = author_id

    async def callback(self, interaction: Interaction) -> None:
        if not await can_interact(interaction, self._author_id):
            return
        values = self.values or []
        if values:
            await self._on_select(interaction, SettingsCategory(values[0]))


class AutoRoleSelect(Select[Any]):
    def __init__(
        self,
        current: Sequence[int],
        on_change: Callable[[Interaction, list[int]], Awaitable[None]],
        *,
        author_id: int | None = None,
    ) -> None:
        super().__init__(
            select_type=ComponentType.role_select,
            placeholder="Select auto-roles",
            min_values=0,
            max_values=MAX_SELECT_VALUES,
            default_values=[SelectDefaultValue(id=role_id, type=SelectDefaultValueType.role) for role_id in current],
        )
        self._on_change = on_change
        self._author_id = author_id

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction, self._author_id):
            await self._on_change(interaction, [role.id for role in self.values or []])


class ServerSettingsView(DesignerView):
    def __init__(
        self,
        settings: ServerSettings,
        category: SettingsCategory,
        *,
        guild: Guild,
        on_change_ai: Callable[[Interaction, str, bool], Awaitable[None]],
        on_change_log_channel: Callable[[Interaction, str, int | None], Awaitable[None]],
        on_change_ignored_channels: Callable[[Interaction, str, list[int]], Awaitable[None]],
        on_change_auto_roles: Callable[[Interaction, list[int]], Awaitable[None]],
        on_change_keep_roles: Callable[[Interaction, bool], Awaitable[None]],
        on_select_category: Callable[[Interaction, SettingsCategory], Awaitable[None]],
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=300)

        components: list[Any] = []
        if category is SettingsCategory.OVERVIEW:
            ignored = (
                f" · Ignored: {len(settings.logging.message_log_ignored_channel_ids)} message, "
                f"{len(settings.logging.voice_log_ignored_channel_ids)} voice"
                if settings.logging.message_log_ignored_channel_ids or settings.logging.voice_log_ignored_channel_ids
                else ""
            )
            components.extend(
                [
                    TextDisplay(
                        f"**AI chat**\n"
                        f"-# Mentions: {_on_off(settings.ai.mention_enabled)} · "
                        f"Replies: {_on_off(settings.ai.reply_enabled)}"
                    ),
                    TextDisplay(
                        f"**Logging**\n"
                        f"-# Member: {_channel(settings.logging.member_log_channel_id)} · "
                        f"Messages: {_channel(settings.logging.message_log_channel_id)} · "
                        f"Voice: {_channel(settings.logging.voice_log_channel_id)}{ignored}"
                    ),
                    TextDisplay(
                        f"**Roles**\n"
                        f"-# Auto-roles: {len(settings.roles.auto_role_ids)} configured · "
                        f"Keep roles: {_on_off(settings.roles.keep_roles_enabled)}"
                    ),
                    TextDisplay("-# Choose a category below to change a setting. Blackwall is configured with `/blackwall`."),
                ]
            )
        elif category is SettingsCategory.AI:
            components.extend(
                [
                    TextDisplay("**AI chat**"),
                    toggle_section(
                        "Mentions",
                        "Respond when someone @mentions Songbird.",
                        settings.ai.mention_enabled,
                        lambda interaction, value: on_change_ai(interaction, "mention_enabled", value),
                        author_id=author_id,
                    ),
                    toggle_section(
                        "Replies",
                        "Respond when someone replies to one of Songbird's messages, without needing an @mention.",
                        settings.ai.reply_enabled,
                        lambda interaction, value: on_change_ai(interaction, "reply_enabled", value),
                        author_id=author_id,
                    ),
                    TextDisplay("-# These settings only affect passive guild chat. DMs and slash commands are unaffected."),
                ]
            )
        elif category is SettingsCategory.LOGGING:
            components.extend(
                [
                    TextDisplay("**Member log**\n-# Joins, leaves, and bans."),
                    ActionRow(
                        ChannelSelect(
                            "Select a member log channel",
                            settings.logging.member_log_channel_id,
                            lambda interaction, value: on_change_log_channel(interaction, "member_log_channel_id", value),
                            channel_types=_LOG_CHANNEL_TYPES,
                            author_id=author_id,
                        )
                    ),
                    TextDisplay("**Message log**\n-# Deleted and edited messages."),
                    ActionRow(
                        ChannelSelect(
                            "Select a message log channel",
                            settings.logging.message_log_channel_id,
                            lambda interaction, value: on_change_log_channel(interaction, "message_log_channel_id", value),
                            channel_types=_LOG_CHANNEL_TYPES,
                            author_id=author_id,
                        )
                    ),
                    TextDisplay("**Ignored message channels**\n-# Events from these channels are not logged. Up to 25 channels."),
                    ActionRow(
                        MultiChannelSelect(
                            "Select channels to ignore",
                            _existing_channel_ids(guild, settings.logging.message_log_ignored_channel_ids),
                            lambda interaction, value: on_change_ignored_channels(
                                interaction, "message_log_ignored_channel_ids", value
                            ),
                            channel_types=_MESSAGE_IGNORE_CHANNEL_TYPES,
                            author_id=author_id,
                        )
                    ),
                    TextDisplay("**Voice log**\n-# Voice joins, leaves, and moves."),
                    ActionRow(
                        ChannelSelect(
                            "Select a voice log channel",
                            settings.logging.voice_log_channel_id,
                            lambda interaction, value: on_change_log_channel(interaction, "voice_log_channel_id", value),
                            channel_types=_LOG_CHANNEL_TYPES,
                            author_id=author_id,
                        )
                    ),
                    TextDisplay("**Ignored voice channels**\n-# Voice events in these channels are not logged. Up to 25 channels."),
                    ActionRow(
                        MultiChannelSelect(
                            "Select voice channels to ignore",
                            _existing_channel_ids(guild, settings.logging.voice_log_ignored_channel_ids),
                            lambda interaction, value: on_change_ignored_channels(
                                interaction, "voice_log_ignored_channel_ids", value
                            ),
                            channel_types=_VOICE_IGNORE_CHANNEL_TYPES,
                            author_id=author_id,
                        )
                    ),
                    TextDisplay(
                        "-# Logging is off until a channel is selected. Songbird does not store logged message content. "
                        "Blackwall is configured with `/blackwall`."
                    ),
                ]
            )
        elif category is SettingsCategory.ROLES:
            unassignable = _unassignable_roles(guild, settings.roles.auto_role_ids)
            components.extend(
                [
                    TextDisplay("**Auto-roles**\n-# Roles granted to humans who join. Up to 25 roles."),
                    ActionRow(
                        AutoRoleSelect(
                            [role.id for role in _existing_roles(guild, settings.roles.auto_role_ids)],
                            on_change_auto_roles,
                            author_id=author_id,
                        )
                    ),
                    toggle_section(
                        "Keep roles",
                        "Store a member's roles when they leave and restore them when they rejoin.",
                        settings.roles.keep_roles_enabled,
                        lambda interaction, value: on_change_keep_roles(interaction, value),
                        author_id=author_id,
                    ),
                ]
            )
            if unassignable:
                mentions = ", ".join(role.mention for role in unassignable)
                components.append(
                    TextDisplay(
                        f"⚠️ **Songbird cannot assign these roles:** {mentions}\n"
                        "-# Remove them, or move them below Songbird's highest role."
                    )
                )
            components.append(
                TextDisplay("-# Applies to members who join after saving. Roles must sit below Songbird's highest role.")
            )

        container = generate_container(
            title="## Server Settings",
            subtitle=f"-# {guild.name} · {_CATEGORY_META[category][0]}",
            components=components,
            delete_author_id=author_id,
        )
        self.add_item(container)
        self.add_item(ActionRow(SettingsCategorySelect(category, on_select_category, author_id=author_id)))
