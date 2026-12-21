from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any

from discord import (
    AppEmoji,
    ButtonStyle,
    ChannelType,
    Color,
    ComponentType,
    Forbidden,
    GuildEmoji,
    Interaction,
    NotFound,
    PartialEmoji,
    SelectDefaultValue,
    SelectDefaultValueType,
    SeparatorSpacingSize,
)
from discord.ui import ActionRow, BaseView, Button, Container, DesignerView, Section, Select, TextDisplay, ViewItem

from songbird.utils import emojis
from songbird.utils.constants import SColor, Text
from songbird.utils.permissions import can_interact

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot
    from songbird.config import SupportLink

INVITE_LINK = "https://discord.com/oauth2/authorize?client_id="

# ponytail: Discord caps a select at 25 values. A guild needing more would need paged selects.
MAX_SELECT_VALUES = 25


class BotLinkRow(ActionRow[Any]):
    """Install, source, issues, privacy and terms links shared by the about and help menus."""

    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__()

        # Discord's dialog behind this link asks whether to install to the account or to a server.
        invite_link = INVITE_LINK + str(bot.user.id) if bot.user else ""
        self.add_item(Button(label="Add App", url=invite_link, disabled=not bot.app_info.bot_public, style=ButtonStyle.url))

        source_link = bot.settings.bot.source_code_url
        self.add_item(Button(label="Source", url=source_link, disabled=not source_link))

        issues_link = bot.settings.bot.issues_url
        self.add_item(Button(label="Issues", url=issues_link, disabled=not issues_link))

        privacy_link = bot.settings.bot.privacy_policy_url
        self.add_item(Button(label="Privacy", url=privacy_link, disabled=not privacy_link))

        terms_link = bot.settings.bot.terms_of_service_url
        self.add_item(Button(label="Terms", url=terms_link, disabled=not terms_link))


class SupportRow(ActionRow[Any]):
    """Configured donation links, rendered only when there is at least one."""

    def __init__(self, links: Sequence["SupportLink"]) -> None:
        super().__init__()
        for link in links:
            self.add_item(Button(label=link.label, url=link.url, style=ButtonStyle.url))


class ChannelSelect(Select[Any]):
    """Shared text/news/thread channel picker with a clearable value."""

    def __init__(
        self,
        placeholder: str,
        current: int | None,
        on_change: Callable[[Interaction, int | None], Any],
        *,
        channel_types: Sequence[ChannelType] | None = None,
        min_values: int = 0,
        author_id: int | None = None,
    ) -> None:
        super().__init__(
            select_type=ComponentType.channel_select,
            placeholder=placeholder,
            min_values=min_values,
            max_values=1,
            channel_types=list(channel_types or [ChannelType.text, ChannelType.news]),
            default_values=[SelectDefaultValue(id=current, type=SelectDefaultValueType.channel)] if current else [],
        )
        self._on_change = on_change
        self._author_id = author_id

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction, self._author_id):
            values = self.values or []
            await self._on_change(interaction, values[0].id if values else None)


class MultiChannelSelect(Select[Any]):
    """Shared multi-channel picker with multiple defaults and a clearable value."""

    def __init__(
        self,
        placeholder: str,
        current: Sequence[int],
        on_change: Callable[[Interaction, list[int]], Any],
        *,
        channel_types: Sequence[ChannelType] | None = None,
        max_values: int = MAX_SELECT_VALUES,
        author_id: int | None = None,
    ) -> None:
        super().__init__(
            select_type=ComponentType.channel_select,
            placeholder=placeholder,
            min_values=0,
            max_values=max_values,
            channel_types=list(channel_types or [ChannelType.text, ChannelType.news]),
            default_values=[SelectDefaultValue(id=channel_id, type=SelectDefaultValueType.channel) for channel_id in current],
        )
        self._on_change = on_change
        self._author_id = author_id

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction, self._author_id):
            await self._on_change(interaction, [channel.id for channel in self.values or []])


class DeleteButton(Button[Any]):
    def __init__(self, author_id: int | None = None) -> None:
        super().__init__(label=Text.EMOJI_X)
        self._author_id = author_id

    async def callback(self, interaction: Interaction) -> None:
        if not await can_interact(interaction, self._author_id):
            return
        await interaction.response.defer()
        await _delete_interaction_message(interaction)


async def _delete_interaction_message(interaction: Interaction) -> None:
    """Delete the message a component sits on, ephemeral, followup or channel message."""
    if interaction.message is None:
        return
    try:
        if interaction.message.flags.ephemeral:
            # Ephemeral messages have no channel copy, so message.delete() returns 404.
            await interaction.delete_original_response()
        else:
            try:
                await interaction.message.delete()
            except Forbidden:
                # User-install apps run where the bot is not a guild member, so the channel
                # route is forbidden. The interaction webhook owns every message the app
                # sent, so delete through it: the original response directly, followups by id.
                if (await interaction.original_response()).id == interaction.message.id:
                    await interaction.delete_original_response()
                else:
                    await interaction.followup.delete_message(interaction.message.id)
    except NotFound:
        # Already gone, which is the outcome the callers want anyway.
        pass


class _DirectionalButton(Button[Any]):
    def __init__(self, emoji: str | GuildEmoji | AppEmoji | PartialEmoji, view: BaseView) -> None:
        super().__init__(emoji=emoji)
        self._target_view = view

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction):
            await interaction.response.edit_message(view=self._target_view)


class BackButton(_DirectionalButton):
    def __init__(self, view: BaseView):
        super().__init__(emoji=emojis.PURPLE_ARROW_LEFT, view=view)


class ForwardButton(_DirectionalButton):
    def __init__(self, view: BaseView):
        super().__init__(emoji=emojis.PURPLE_ARROW_RIGHT, view=view)


def generate_container(
    title: str,
    components: Sequence[ViewItem[Any]],
    subtitle: str | None = None,
    color: Color = SColor.SONGBIRD,
    delete_author_id: int | None = None,
    *,
    delete_button: bool = True,
) -> Container[Any]:
    container: Container[Any] = Container(color=color)

    if delete_button:
        header: Section[Any] = Section(
            TextDisplay(title),
            accessory=DeleteButton(delete_author_id),
        )
        if subtitle:
            header.add_text(subtitle)
        container.add_item(header)
    else:
        # Discord requires every Section to carry an accessory, so a header with
        # no delete button is plain text instead.
        container.add_item(TextDisplay(title))
        if subtitle:
            container.add_item(TextDisplay(subtitle))

    if components:
        container.add_separator(divider=True, spacing=SeparatorSpacingSize.large)

    for component in components:
        container.add_item(component)

    return container


def success_view(title: str, description: str | None = None) -> DesignerView:
    view = DesignerView(timeout=60)
    view.add_item(generate_container(title=f"## {title}", subtitle=description, components=[]))
    return view


def generate_back_container(
    title: str,
    view: BaseView,
    components: Sequence[ViewItem[Any]],
    subtitle: str | None = None,
    color: Color = SColor.SONGBIRD,
) -> Container[Any]:
    container: Container[Any] = Container(color=color)

    header: Section[Any] = Section(TextDisplay(title), accessory=BackButton(view))
    if subtitle:
        header.add_text(subtitle)

    container.add_item(header)

    if components:
        container.add_separator(divider=True, spacing=SeparatorSpacingSize.large)

    for component in components:
        container.add_item(component)

    return container


class ToggleButton(Button[Any]):
    def __init__(
        self,
        enabled: bool,
        on_change: Callable[[Interaction, bool], Any],
        *,
        author_id: int | None = None,
    ) -> None:
        super().__init__(
            label="On" if enabled else "Off",
            style=ButtonStyle.success if enabled else ButtonStyle.danger,
        )
        self._enabled = enabled
        self._on_change = on_change
        self._author_id = author_id

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction, self._author_id):
            await self._on_change(interaction, not self._enabled)


def toggle_section(
    label: str,
    description: str,
    enabled: bool,
    on_change: Callable[[Interaction, bool], Any],
    *,
    author_id: int | None = None,
) -> Section[Any]:
    return Section(
        TextDisplay(f"**{label}**\n{description}"),
        accessory=ToggleButton(enabled, on_change, author_id=author_id),
    )


class _ConfirmActionButton(Button[Any]):
    def __init__(self, label: str, style: ButtonStyle, callback_fn: Callable[[Interaction], Awaitable[None]]) -> None:
        super().__init__(label=label, style=style)
        self._callback_fn = callback_fn

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction):
            await self._callback_fn(interaction)


class ConfirmView(DesignerView):
    def __init__(
        self,
        prompt: str,
        confirm_callback: Callable[[Interaction], Awaitable[None]],
        cancel_callback: Callable[[Interaction], Awaitable[None]] | None = None,
        subtitle: str | None = None,
        confirm_label: str = "Confirm",
        cancel_label: str = "Cancel",
        timeout: int = 180,
        color: Color = SColor.SONGBIRD,
    ) -> None:
        super().__init__(timeout=timeout)

        container: Container[Any] = Container(color=color)
        header: Section[Any] = Section(TextDisplay(prompt), accessory=DeleteButton())
        if subtitle:
            header.add_text(subtitle)
        container.add_item(header)
        container.add_separator(divider=True, spacing=SeparatorSpacingSize.large)

        container.add_item(
            ActionRow(
                _ConfirmActionButton(confirm_label, ButtonStyle.danger, confirm_callback),
                _ConfirmActionButton(cancel_label, ButtonStyle.secondary, cancel_callback or _default_cancel),
            )
        )
        self.add_item(container)


async def _default_cancel(interaction: Interaction) -> None:
    await interaction.response.defer()
    await _delete_interaction_message(interaction)


class CallbackButton(Button[Any]):
    """A button that runs a caller-owned async callback after the owner check."""

    def __init__(
        self,
        label: str,
        callback_fn: Callable[[Interaction], Awaitable[None]],
        *,
        style: ButtonStyle = ButtonStyle.secondary,
        author_id: int | None = None,
        disabled: bool = False,
        custom_id: str | None = None,
    ) -> None:
        super().__init__(label=label, style=style, disabled=disabled, custom_id=custom_id)
        self._callback_fn = callback_fn
        self._author_id = author_id

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction, self._author_id):
            await self._callback_fn(interaction)
