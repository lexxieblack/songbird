from collections.abc import Callable
from typing import Any

from discord import (
    ChannelType,
    Color,
    ComponentType,
    Interaction,
    MediaGalleryItem,
    SelectDefaultValue,
    SelectDefaultValueType,
    SelectOption,
)
from discord.ui import (
    ActionRow,
    DesignerView,
    MediaGallery,
    Select,
    Separator,
    TextDisplay,
)

from songbird.config import Settings
from songbird.db.models.management.blackwall import BlackwallPunishment
from songbird.ui.custom_components import generate_container
from songbird.ui.views.blackwall.buttons import ButtonRow
from songbird.utils.permissions import can_interact


class ChannelSelect(Select[Any]):
    def __init__(
        self,
        placeholder: str,
        current: int | None,
        on_change: Callable[[Interaction, int | None], Any],
    ) -> None:
        super().__init__(
            select_type=ComponentType.channel_select,
            placeholder=placeholder,
            min_values=0,
            max_values=1,
            channel_types=[ChannelType.text, ChannelType.news],
            default_values=[SelectDefaultValue(id=current, type=SelectDefaultValueType.channel)] if current else [],
        )
        self._on_change = on_change

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction):
            values = self.values or []
            await self._on_change(interaction, values[0].id if values else None)


class RolesSelect(Select[Any]):
    def __init__(self, current: list[int], on_change: Callable[[Interaction, list[int]], Any]) -> None:
        super().__init__(
            select_type=ComponentType.role_select,
            placeholder="Select roles",
            min_values=0,
            max_values=25,
            default_values=[SelectDefaultValue(id=role_id, type=SelectDefaultValueType.role) for role_id in current],
        )
        self._on_change = on_change

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction):
            await self._on_change(interaction, [role.id for role in self.values or []])


class PunishmentSelect(Select[Any]):
    def __init__(
        self,
        current: BlackwallPunishment,
        on_change: Callable[[Interaction, BlackwallPunishment], Any],
    ) -> None:
        super().__init__(
            placeholder="Select punishment",
            min_values=1,
            max_values=1,
            options=[
                SelectOption(label=punishment.value.title(), value=punishment.value, default=punishment is current)
                for punishment in BlackwallPunishment
            ],
        )
        self._on_change = on_change

    async def callback(self, interaction: Interaction) -> None:
        if not await can_interact(interaction):
            return
        values = self.values or []
        if values:
            await self._on_change(interaction, BlackwallPunishment(values[0]))


class BlackwallView(DesignerView):
    def __init__(
        self,
        channel_id: int | None,
        log_channel_id: int | None,
        roles: list[int],
        banned_count: int | None,
        punishment: BlackwallPunishment,
        on_change_channel: Callable[[Interaction, int | None], Any],
        on_change_log_channel: Callable[[Interaction, int | None], Any],
        on_change_roles: Callable[[Interaction, list[int]], Any],
        on_change_punishment: Callable[[Interaction, BlackwallPunishment], Any],
        settings: Settings,
    ):
        super().__init__(timeout=300)

        components: list[Any] = []

        if settings.blackwall.image_url:
            components.append(MediaGallery(MediaGalleryItem(url=settings.blackwall.image_url)))  # type: ignore[no-untyped-call]
            components.append(Separator(divider=False))

        components.extend(
            [
                TextDisplay("**Blackwall Channel**"),
                ActionRow(ChannelSelect("Select channel", channel_id, on_change_channel)),
                TextDisplay("**Log Channel**"),
                ActionRow(ChannelSelect("Select channel", log_channel_id, on_change_log_channel)),
                TextDisplay("**Whitelisted Roles**"),
                ActionRow(RolesSelect(roles, on_change_roles)),
                TextDisplay("**Punishment**"),
                ActionRow(PunishmentSelect(punishment, on_change_punishment)),
                Separator(),
                ButtonRow(settings.blackwall.warning_url, channel_id),
            ]
        )

        self.add_item(
            generate_container(
                title="## Blackwall Settings",
                subtitle=f"Triggered {banned_count or 0} times",
                components=components,
                color=Color.red(),
            )
        )
