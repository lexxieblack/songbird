from io import BytesIO

from discord import AllowedMentions, File, InputTextStyle, Interaction
from discord.ui import DesignerModal, InputText, Label

from songbird.utils.logging import get_logger

logger = get_logger(__name__)


class FileModal(DesignerModal):
    def __init__(self) -> None:
        self.text = InputText(
            placeholder="Enter the text you want to send...",
            style=InputTextStyle.paragraph,
            min_length=1,
            max_length=4000,
            required=True,
        )
        self.extension = InputText(placeholder="txt", required=False)

        super().__init__(
            Label("Text to send", self.text),
            Label("File extension (e.g., txt, md, py)", self.extension),
            title="Upload Text as a File",
        )

    async def callback(self, interaction: Interaction) -> None:
        text = self.text.value or ""
        extension = (self.extension.value or "").strip() or "txt"

        file = File(
            fp=BytesIO(text.encode("utf-8")),
            filename=f"file.{extension}",
        )
        await interaction.response.send_message(file=file, allowed_mentions=AllowedMentions.none())
