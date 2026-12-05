from collections.abc import Awaitable, Callable
from typing import Any

from discord import Interaction, SelectOption
from discord.ui import ActionRow, Button, DesignerView, Select, TextDisplay

from songbird.db.models.management.bot_settings import BotStatus
from songbird.ui.custom_components import generate_container
from songbird.ui.modals.bot_settings import ActivityModal
from songbird.utils.permissions import can_interact

_STATUS_OPTIONS = (
    (BotStatus.ONLINE, "Online"),
    (BotStatus.IDLE, "Idle / Away"),
    (BotStatus.DND, "Do Not Disturb"),
    (BotStatus.INVISIBLE, "Invisible"),
)


class StatusSelect(Select[Any]):
    def __init__(self, current: BotStatus, on_change: Callable[[Interaction, BotStatus], Any]) -> None:
        super().__init__(
            placeholder="Select status",
            min_values=1,
            max_values=1,
            options=[SelectOption(label=label, value=status.value, default=status is current) for status, label in _STATUS_OPTIONS],
        )
        self._on_change = on_change

    async def callback(self, interaction: Interaction) -> None:
        if not await can_interact(interaction):
            return
        values = self.values or []
        if values:
            await self._on_change(interaction, BotStatus(values[0]))


class EditActivityButton(Button[Any]):
    def __init__(self, activity: str | None, on_submit: Callable[[Interaction, str | None], Awaitable[None]]) -> None:
        super().__init__(label="Edit status message")
        self._activity = activity
        self._on_submit = on_submit

    async def callback(self, interaction: Interaction) -> None:
        if await can_interact(interaction):
            await interaction.response.send_modal(ActivityModal(self._activity, self._on_submit))


class BotSettingsView(DesignerView):
    def __init__(
        self,
        status: BotStatus,
        activity: str | None,
        on_change_status: Callable[[Interaction, BotStatus], Any],
        on_submit_activity: Callable[[Interaction, str | None], Awaitable[None]],
    ) -> None:
        super().__init__(timeout=300)

        components: list[Any] = [
            TextDisplay("**Status**"),
            ActionRow(StatusSelect(status, on_change_status)),
            TextDisplay("**Status Message**"),
            TextDisplay(f"-# {activity}" if activity else "-# No status message"),
            ActionRow(EditActivityButton(activity, on_submit_activity)),
        ]

        self.add_item(generate_container(title="## Bot Settings", subtitle="Presence", components=components))
