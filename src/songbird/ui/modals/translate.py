from collections.abc import Awaitable, Callable

from discord import AllowedMentions, Attachment, HTTPException, InputTextStyle, Interaction, Message
from discord.ui import DesignerModal, InputText, Label

from songbird.models.image_translation import ImageTranslationError, ImageTranslationResult
from songbird.models.translation import TranslationError
from songbird.ui.views.translate import TranslateView, image_translation_reply
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

TextCallback = Callable[[str, str, str | None], Awaitable[tuple[str, str, str]]]
ImageCallback = Callable[[bytes, str, str], Awaitable[ImageTranslationResult]]
ImageUrlCallback = Callable[[str, str, str], Awaitable[ImageTranslationResult]]


class TranslateModal(DesignerModal):
    def __init__(self, translate_callback: TextCallback) -> None:
        self.translate_callback = translate_callback
        self.source_language = InputText(placeholder="auto", required=False)
        self.target_language = InputText(placeholder="english", required=False)
        self.text = InputText(
            placeholder="Hello world",
            style=InputTextStyle.paragraph,
            min_length=1,
            max_length=4000,
        )

        super().__init__(
            Label("Text to Translate", self.text),
            Label("Source Language (Optional)", self.source_language),
            Label("Target Language", self.target_language),
            title="Translate Text",
        )

    async def callback(self, interaction: Interaction) -> None:
        await interaction.response.defer()

        source_language = (self.source_language.value or "").strip() or "auto"
        target_language = (self.target_language.value or "").strip() or "english"
        text = (self.text.value or "").strip()
        try:
            source_name, target_name, translated_text = await self.translate_callback(text, target_language, source_language)
        except TranslationError as e:
            await interaction.followup.send(str(e), ephemeral=True, allowed_mentions=AllowedMentions.none())
            return

        view = TranslateView(source_name, target_name, translated_text)
        await interaction.followup.send(view=view, allowed_mentions=AllowedMentions.none())


class TranslateMessageModal(DesignerModal):
    def __init__(
        self,
        message: Message,
        translate_callback: Callable[[str, str], Awaitable[tuple[str, str, str]]],
        image_callback: ImageCallback | None = None,
        image_url_callback: ImageUrlCallback | None = None,
        attachment: Attachment | None = None,
        image_url: str | None = None,
    ) -> None:
        has_image = attachment is not None or image_url is not None

        self.text = message.content
        self.attachment = attachment
        self.image_url = image_url
        self.translate_callback = translate_callback
        self.image_callback = image_callback
        self.image_url_callback = image_url_callback
        self.target_language = InputText(placeholder="english", required=False)
        self.source_language = InputText(placeholder="auto", required=False)

        if has_image:
            super().__init__(
                Label("Target language", self.target_language),
                Label(
                    "Source language (optional)",
                    self.source_language,
                    description="Missing a language? Ask for it with /feedback.",
                ),
                title="Translate Image",
            )
        else:
            super().__init__(Label("Target language", self.target_language), title="Translate Text")

    async def callback(self, interaction: Interaction) -> None:
        target_language = (self.target_language.value or "").strip() or "english"
        source_language = (self.source_language.value or "").strip() or "auto"

        if self.attachment is not None or self.image_url is not None:
            await self._translate_image(interaction, target_language, source_language)
            return

        if self.text == "":
            await interaction.respond("Nothing to translate.", ephemeral=True, allowed_mentions=AllowedMentions.none())
            return

        await interaction.response.defer()
        try:
            source_name, target_name, translated_text = await self.translate_callback(self.text, target_language)
        except TranslationError as e:
            await interaction.followup.send(str(e), ephemeral=True, allowed_mentions=AllowedMentions.none())
            return

        view = TranslateView(source_name, target_name, translated_text)
        await interaction.followup.send(view=view, allowed_mentions=AllowedMentions.none())

    async def _translate_image(self, interaction: Interaction, target_language: str, source_language: str) -> None:
        attachment = self.attachment
        if attachment is None and (self.image_url is None or self.image_url_callback is None):
            await interaction.respond("Image translation is unavailable.", ephemeral=True, allowed_mentions=AllowedMentions.none())
            return

        user = interaction.user
        await interaction.response.defer()
        try:
            if attachment is not None:
                if self.image_callback is None:
                    raise ImageTranslationError("Image translation is unavailable.")
                result = await self.image_callback(await attachment.read(), target_language, source_language)
            elif self.image_url is not None and self.image_url_callback is not None:
                result = await self.image_url_callback(self.image_url, target_language, source_language)
            else:
                raise ImageTranslationError("Image translation is unavailable.")
        except ImageTranslationError as e:
            logger.warning(
                "Image translation rejected",
                user_id=user.id if user else None,
                username=user.name if user else None,
                error=e,
            )
            await interaction.followup.send(content=str(e), ephemeral=True, allowed_mentions=AllowedMentions.none())
            return
        except HTTPException as e:
            logger.warning(
                "Image download failed",
                user_id=user.id if user else None,
                username=user.name if user else None,
                error=e,
            )
            await interaction.followup.send(
                content="I could not download that image.",
                ephemeral=True,
                allowed_mentions=AllowedMentions.none(),
            )
            return

        caption, file = image_translation_reply(result)
        await interaction.followup.send(content=caption, file=file, allowed_mentions=AllowedMentions.none())
