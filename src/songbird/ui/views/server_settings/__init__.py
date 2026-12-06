from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Any

from discord import ChannelType, Interaction, SelectOption
from discord.ui import ActionRow, DesignerView, Select, TextDisplay

from songbird.models.server_settings import ServerSettings
from songbird.ui.custom_components import ChannelSelect, generate_container, toggle_section
from songbird.utils.permissions import can_interact


class SettingsCategory(StrEnum):
    OVERVIEW = "overview"
    AI = "ai"
    MODERATION = "moderation"


_CATEGORY_META: dict[SettingsCategory, tuple[str, str, str]] = {
    SettingsCategory.OVERVIEW: ("Overview", "🏠", "Current configuration"),
    SettingsCategory.AI: ("AI", "🤖", "Passive chat behaviour"),
    SettingsCategory.MODERATION: ("Moderation", "🛡️", "Member, message, and voice logs"),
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


class ServerSettingsView(DesignerView):
    def __init__(
        self,
        settings: ServerSettings,
        category: SettingsCategory,
        *,
        guild_name: str,
        on_change_ai: Callable[[Interaction, str, bool], Awaitable[None]],
        on_change_log_channel: Callable[[Interaction, str, int | None], Awaitable[None]],
        on_select_category: Callable[[Interaction, SettingsCategory], Awaitable[None]],
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=300)

        components: list[Any] = []
        if category is SettingsCategory.OVERVIEW:
            components.extend(
                [
                    TextDisplay(
                        f"**AI chat**\n"
                        f"-# Mentions: {_on_off(settings.ai.mention_enabled)} · "
                        f"Replies: {_on_off(settings.ai.reply_enabled)}"
                    ),
                    TextDisplay(
                        f"**Moderation logs**\n"
                        f"-# Member: {_channel(settings.logging.member_log_channel_id)} · "
                        f"Messages: {_channel(settings.logging.message_log_channel_id)} · "
                        f"Voice: {_channel(settings.logging.voice_log_channel_id)}"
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
        else:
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
                    TextDisplay(
                        "-# Logging is off until a channel is selected. Songbird does not store logged message content. "
                        "Blackwall is configured with `/blackwall`."
                    ),
                ]
            )

        container = generate_container(
            title="## Server Settings",
            subtitle=f"-# {guild_name} · {_CATEGORY_META[category][0]}",
            components=components,
            delete_author_id=author_id,
        )
        self.add_item(container)
        self.add_item(ActionRow(SettingsCategorySelect(category, on_select_category, author_id=author_id)))
