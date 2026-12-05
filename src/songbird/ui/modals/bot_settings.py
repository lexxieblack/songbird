from collections.abc import Awaitable, Callable

from discord import Interaction
from discord.ui import DesignerModal, InputText, Label


class ActivityModal(DesignerModal):
    def __init__(
        self,
        activity: str | None,
        on_submit: Callable[[Interaction, str | None], Awaitable[None]],
    ) -> None:
        self.activity = InputText(
            placeholder="Leave empty to remove the status message",
            value=activity,
            max_length=128,
            required=False,
        )
        self._on_submit = on_submit
        super().__init__(Label("Status message", self.activity), title="Edit status message")

    async def callback(self, interaction: Interaction) -> None:
        activity = (self.activity.value or "").strip()
        await self._on_submit(interaction, activity or None)
