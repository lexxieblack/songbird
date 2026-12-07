from collections.abc import Awaitable, Callable

from discord import InputTextStyle, Interaction
from discord.ui import DesignerModal, InputText, Label

from songbird.services.memory import MEMORY_MAX_CHARS


class MemoryEditModal(DesignerModal):
    def __init__(
        self,
        content: str | None,
        on_submit: Callable[[Interaction, str], Awaitable[None]],
        *,
        title: str = "Edit memory",
    ) -> None:
        self._on_submit = on_submit
        self.input = InputText(
            placeholder="One durable fact about you...",
            style=InputTextStyle.paragraph,
            min_length=1,
            max_length=MEMORY_MAX_CHARS,
            value=content,
        )
        super().__init__(Label("Memory", self.input), title=title)

    async def callback(self, interaction: Interaction) -> None:
        text = (self.input.value or "").strip()
        if not text:
            await interaction.response.send_message("A memory cannot be empty.", ephemeral=True)
            return
        await self._on_submit(interaction, text)
