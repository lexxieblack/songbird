from songbird.models.image_translation import ImageTranslationResult
from songbird.services.image_translation import ImageTranslationService
from songbird.services.translation import TranslationService
from songbird.utils.logging import get_logger


class TranslateHandler:
    def __init__(
        self,
        translation_service: TranslationService,
        image_translation_service: ImageTranslationService,
    ) -> None:
        self.translation_service = translation_service
        self.image_translation_service = image_translation_service
        self.logger = get_logger(__name__)

    async def translate_image_with_meta(
        self,
        data: bytes,
        target_lang: str = "english",
        source_lang: str | None = "auto",
    ) -> ImageTranslationResult:
        return await self.image_translation_service.translate(data, target_lang, source_lang or "auto")

    async def translate_image_url_with_meta(
        self,
        url: str,
        target_lang: str = "english",
        source_lang: str | None = "auto",
    ) -> ImageTranslationResult:
        return await self.image_translation_service.translate_url(url, target_lang, source_lang or "auto")

    async def translate_with_meta(
        self,
        text: str,
        target_lang: str = "english",
        source_lang: str | None = "auto",
    ) -> tuple[str, str, str]:
        source_lang = source_lang or "auto"
        translated_text, detected_lang = await self.translation_service.translate_with_source(
            text=text,
            target_lang=target_lang,
            source_lang=source_lang,
        )

        if source_lang == "auto":
            source_lang = detected_lang

        source_name = self.get_language_name(source_lang)
        target_name = self.get_language_name(target_lang)

        return source_name, target_name, translated_text

    def get_language_name(self, lang: str) -> str:
        return self.translation_service.get_language_name(lang)
