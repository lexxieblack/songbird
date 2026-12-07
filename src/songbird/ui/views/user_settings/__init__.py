from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Any

from discord import Interaction, SelectOption
from discord.ui import ActionRow, DesignerView, Section, Select, TextDisplay

from songbird.models.user_settings import UserSettings
from songbird.services.memory import MEMORY_LIMIT
from songbird.ui.custom_components import CallbackButton, generate_container, toggle_section
from songbird.utils.permissions import can_interact


class UserSettingsCategory(StrEnum):
    OVERVIEW = "overview"
    AI = "ai"
    DATA = "data"


_CATEGORY_META: dict[UserSettingsCategory, tuple[str, str, str]] = {
    UserSettingsCategory.OVERVIEW: ("Overview", "🏠", "Your current settings"),
    UserSettingsCategory.AI: ("AI", "🤖", "Chat visibility, search, and memory"),
    UserSettingsCategory.DATA: ("Data", "🗂️", "Reset, export, and erase"),
}


def _on_off(enabled: bool) -> str:
    return "On" if enabled else "Off"


class UserSettingsCategorySelect(Select[Any]):
    def __init__(
        self,
        current: UserSettingsCategory,
        on_select: Callable[[Interaction, UserSettingsCategory], Awaitable[None]],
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
            await self._on_select(interaction, UserSettingsCategory(values[0]))


class UserSettingsView(DesignerView):
    def __init__(
        self,
        settings: UserSettings,
        category: UserSettingsCategory,
        memory_count: int,
        *,
        on_toggle: Callable[[Interaction, str, bool], Awaitable[None]],
        on_select_category: Callable[[Interaction, UserSettingsCategory], Awaitable[None]],
        on_manage_memory: Callable[[Interaction], Awaitable[None]],
        on_data_action: Callable[[Interaction, str], Awaitable[None]],
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=300)

        components: list[Any] = []
        if category is UserSettingsCategory.OVERVIEW:
            components.extend(
                [
                    TextDisplay(
                        f"**AI**\n"
                        f"-# Private replies: {_on_off(settings.chat_ephemeral)} · "
                        f"Web search: {_on_off(settings.chat_search_enabled)} · "
                        f"Memory: {_on_off(settings.memory_enabled)}"
                    ),
                    TextDisplay(f"**Memories**\n-# {memory_count} of {MEMORY_LIMIT} stored"),
                    TextDisplay("-# Choose a category below to change a setting."),
                ]
            )
        elif category is UserSettingsCategory.AI:
            components.extend(
                [
                    TextDisplay("**Chat**"),
                    toggle_section(
                        "Private replies",
                        "Only you can see `/chat` replies in servers.",
                        settings.chat_ephemeral,
                        lambda interaction, value: on_toggle(interaction, "chat_ephemeral", value),
                        author_id=author_id,
                    ),
                    toggle_section(
                        "Web search",
                        "Let `/chat` use Google Search for current information.",
                        settings.chat_search_enabled,
                        lambda interaction, value: on_toggle(interaction, "chat_search_enabled", value),
                        author_id=author_id,
                    ),
                    TextDisplay("**Memory**"),
                    toggle_section(
                        "Memory",
                        "Let Songbird save durable facts about you. Turning it off keeps stored memories but stops new saves.",
                        settings.memory_enabled,
                        lambda interaction, value: on_toggle(interaction, "memory_enabled", value),
                        author_id=author_id,
                    ),
                    ActionRow(
                        CallbackButton(
                            f"Manage memories ({memory_count} of {MEMORY_LIMIT})",
                            on_manage_memory,
                            author_id=author_id,
                        )
                    ),
                    TextDisplay(
                        "-# Public `/chat` replies can reference private conversation history. They are private by default."
                    ),
                ]
            )
        else:
            components.extend(
                [
                    TextDisplay("**Conversation**\n-# These actions only touch the database. Discord messages stay."),
                    _data_section(
                        "Reset conversation",
                        "Delete every message in your shared DM and `/chat` history.",
                        "Reset",
                        lambda interaction: on_data_action(interaction, "reset"),
                        author_id,
                    ),
                    _data_section(
                        "Delete last message",
                        "Remove the newest message from your shared conversation.",
                        "Delete",
                        lambda interaction: on_data_action(interaction, "delete_last"),
                        author_id,
                    ),
                    _data_section(
                        "Export data",
                        "Download your conversation, guild messages, and memories as JSON.",
                        "Export",
                        lambda interaction: on_data_action(interaction, "export"),
                        author_id,
                    ),
                    _data_section(
                        "Erase everything",
                        "Delete all of your stored data. Discord messages stay. This cannot be undone.",
                        "Erase",
                        lambda interaction: on_data_action(interaction, "erase"),
                        author_id,
                    ),
                ]
            )

        container = generate_container(
            title="## User Settings",
            subtitle=f"-# {_CATEGORY_META[category][0]}",
            components=components,
            delete_author_id=author_id,
        )
        self.add_item(container)
        self.add_item(ActionRow(UserSettingsCategorySelect(category, on_select_category, author_id=author_id)))


def _data_section(
    title: str,
    description: str,
    label: str,
    callback: Callable[[Interaction], Awaitable[None]],
    author_id: int | None,
) -> Any:
    return Section(
        TextDisplay(f"**{title}**\n-# {description}"),
        accessory=CallbackButton(label, callback, author_id=author_id),
    )
