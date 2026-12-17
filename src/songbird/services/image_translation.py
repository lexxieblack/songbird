"""Translate text inside an image and redraw it in place."""

import asyncio
from urllib.parse import urlparse

import httpx
from PIL import Image
from structlog import BoundLogger

from songbird.config import TranslationSettings
from songbird.models.image_translation import ImageTranslationError, ImageTranslationResult
from songbird.models.ocr import TextParagraph
from songbird.models.translation import TranslationError
from songbird.services.translation import TranslationService
from songbird.utils import image as images
from songbird.utils import ocr
from songbird.utils.logging import get_logger


def _is_discord_proxy(url: str) -> bool:
    """Only Discord's embed proxy is fetched, so user links never reach the bot host directly."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        return False
    return host == "cdn.discordapp.com" or host.endswith((".discordapp.net", ".discordapp.com"))


def _ocr_is_weak(paragraphs: list[TextParagraph]) -> bool:
    words = [word for paragraph in paragraphs for line in paragraph.lines for word in line.words]
    if not words:
        return True
    if sum(character.isalpha() for word in words for character in word.text) < 3:
        return True
    return sum(word.confidence for word in words) / len(words) < 60.0


class ImageTranslationService:
    def __init__(
        self,
        translation: TranslationService,
        settings: TranslationSettings,
        logger: BoundLogger | None = None,
    ) -> None:
        self.translation = translation
        self.settings = settings
        self.logger = logger or get_logger(__name__)
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(10.0), follow_redirects=False)

    async def close(self) -> None:
        await self._client.aclose()

    async def translate_url(self, url: str, target_lang: str, source_lang: str = "auto") -> ImageTranslationResult:
        """Translate an image behind Discord's embed proxy, never a user-supplied host."""
        data = await self._download(url)
        return await self.translate(data, target_lang, source_lang)

    async def _download(self, url: str) -> bytes:
        if not _is_discord_proxy(url):
            raise ImageTranslationError("That link is not an image I can read.")

        try:
            async with self._client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise ImageTranslationError("I could not download that image.")
                content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if not content_type.startswith("image/"):
                    raise ImageTranslationError("That link is not an image I can read.")

                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > self.settings.max_image_bytes:
                        raise ImageTranslationError("That image is larger than the limit.")
                return bytes(data)
        except httpx.HTTPError as e:
            raise ImageTranslationError("I could not download that image.") from e

    async def _read_text(self, image: Image.Image, language_set: str) -> list[TextParagraph]:
        return await asyncio.to_thread(ocr.read_text, image, language_set, self.settings.tesseract_binary)

    async def translate(self, data: bytes, target_lang: str, source_lang: str = "auto") -> ImageTranslationResult:
        """OCR the image, translate every box in one request, and return the redrawn image."""
        if not data:
            raise ImageTranslationError("That attachment was empty.")
        limit_mb = self.settings.max_image_bytes // (1024 * 1024)
        if len(data) > self.settings.max_image_bytes:
            raise ImageTranslationError(f"That image is larger than {limit_mb} MB.")
        if self.translation.get_language_code(target_lang) is None:
            raise ImageTranslationError(f"'{target_lang}' is not a language I can translate to.")

        image = await asyncio.to_thread(images.load_image, data, self.settings.max_image_side)
        resolved_set = await asyncio.to_thread(
            ocr.resolve_languages,
            self.settings.ocr_languages,
            source_lang or "auto",
            self.settings.tesseract_binary,
        )
        auto_source = (source_lang or "auto").lower() == "auto"
        language_set = resolved_set
        if auto_source and "+" in resolved_set:
            primary = resolved_set.split("+")[0]
            language_set = primary
            paragraphs = await self._read_text(image, primary)
            if _ocr_is_weak(paragraphs):
                fallback = await self._read_text(image, resolved_set)
                if fallback:
                    paragraphs = fallback
                    language_set = resolved_set
        else:
            paragraphs = await self._read_text(image, language_set)
        if not paragraphs:
            raise ImageTranslationError("I could not find any text in that image.")

        try:
            translated, detected = await self.translation.translate_batch(
                [paragraph.text for paragraph in paragraphs], target_lang, source_lang
            )
        except TranslationError as e:
            raise ImageTranslationError("Google Translate is not responding right now.") from e

        if auto_source and "+" in resolved_set and detected:
            detected_pack = ocr.tesseract_language(detected)
            if detected_pack and detected_pack in resolved_set.split("+") and detected_pack != language_set:
                refined = await self._read_text(image, detected_pack)
                if refined:
                    if [paragraph.text for paragraph in refined] == [paragraph.text for paragraph in paragraphs]:
                        for paragraph, text in zip(refined, translated, strict=True):
                            paragraph.translated = text.strip()
                        paragraphs, language_set = refined, detected_pack
                    else:
                        try:
                            refined_translated, refined_detected = await self.translation.translate_batch(
                                [paragraph.text for paragraph in refined], target_lang, source_lang
                            )
                        except TranslationError:
                            pass
                        else:
                            paragraphs, translated = refined, refined_translated
                            detected = refined_detected or detected
                            language_set = detected_pack

        for paragraph, text in zip(paragraphs, translated, strict=True):
            paragraph.translated = text.strip()

        source_code = self.translation.get_language_code(source_lang) if (source_lang or "auto").lower() != "auto" else detected
        target_code = self.translation.get_language_code(target_lang) or "en"
        if (
            source_code
            and source_code != target_code
            and all(paragraph.translated.strip() == paragraph.text.strip() for paragraph in paragraphs)
        ):
            raise ImageTranslationError("Google Translate returned the original text. Please try again.")
        rendered = await asyncio.to_thread(images.render, image, paragraphs, target_code)

        self.logger.info(
            "Image translated",
            source_lang=detected or source_lang,
            target_lang=target_lang,
            paragraphs=len(paragraphs),
            lines=sum(len(paragraph.lines) for paragraph in paragraphs),
            words=sum(len(line.words) for paragraph in paragraphs for line in paragraph.lines),
            ocr_languages=language_set,
            output_bytes=len(rendered),
        )
        source = detected if (source_lang or "auto").lower() == "auto" else source_lang
        return ImageTranslationResult(
            image=rendered,
            source_name=self.translation.get_language_name(source or "auto"),
            target_name=self.translation.get_language_name(target_lang),
        )
