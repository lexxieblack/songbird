from discord import Bot, InputTextStyle, Interaction
from discord.ui import DesignerModal, InputText, Label

from songbird.db.models.feedback.exceptions import FeedbackChannelNotFoundError, NotForumChannel
from songbird.services.container import ServiceContainer
from songbird.utils.logging import get_logger

logger = get_logger(__name__)


class FeedbackModal(DesignerModal):
    def __init__(self, services: ServiceContainer, bot: Bot) -> None:
        self.services = services
        self.bot = bot
        self.text = InputText(
            placeholder="Enter the message you want to send...",
            style=InputTextStyle.paragraph,
            min_length=1,
            max_length=4000,
        )

        super().__init__(Label("Message to send", self.text), title="Submit Feedback")

    async def callback(self, interaction: Interaction) -> None:
        text = self.text.value
        if not text:
            return

        if not interaction.user:
            return

        # Acknowledge within the 3s window; thread creation and the DB can be slow.
        await interaction.response.defer(ephemeral=True)

        try:
            delivered = await self.services.feedback.send(
                self.bot,
                user_id=interaction.user.id,
                user_name=interaction.user.name,
                message=text,
            )
        except (NotForumChannel, FeedbackChannelNotFoundError):
            await interaction.followup.send("Error: feedback channel not set up properly", ephemeral=True)
            return

        if delivered:
            await interaction.followup.send("Feedback sent successfully!", ephemeral=True)
        else:
            await interaction.followup.send("Could not deliver your feedback. Please try again later.", ephemeral=True)
