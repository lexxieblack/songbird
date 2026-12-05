from discord import InputTextStyle, Interaction
from discord.ui import DesignerModal, InputText, Label

from songbird.services.container import ServiceContainer
from songbird.utils.logging import get_logger

logger = get_logger(__name__)


class UserInfoModal(DesignerModal):
    def __init__(self, services: ServiceContainer, user_info: str | None = None) -> None:
        self.services = services
        self.info_text = InputText(
            placeholder="Enter the text you want memorized...",
            style=InputTextStyle.paragraph,
            min_length=1,
            max_length=1000,
            value=user_info,
        )

        super().__init__(Label("Information to memorize", self.info_text), title="Edit your information")

    @classmethod
    async def create(cls, user_id: int, services: ServiceContainer) -> "UserInfoModal":
        profile = await services.profiles.find(user_id)
        return cls(services, profile.memory if profile is not None else None)

    async def callback(self, interaction: Interaction) -> None:
        text = self.info_text.value or ""
        if not interaction.user:
            await interaction.response.send_message("Error: user not found", ephemeral=True)
            return

        logger.debug("Saving user info", user_id=interaction.user.id, username=interaction.user.name, info=text)
        await self.services.profiles.save(interaction.user.id, text)
        await interaction.response.send_message("Information saved successfully!", ephemeral=True)
