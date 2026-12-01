"""Translate text inside an image and redraw it in place."""

import asyncio
from urllib.parse import urlparse

import httpx
from structlog import BoundLogger

from songbird.config import TranslationSettings
from songbird.models.image_translation import ImageTranslationError, ImageTranslationResult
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

    async def translate_url(self, url: str, target_lang: str, source_lang: str = "auto") -> ImageTranslationResult:
        """Translate an image behind Discord's embed proxy, never a user-supplied host."""
        data = await self._download(url)
        return await self.translate(data, target_lang, source_lang)

    async def _download(self, url: str) -> bytes:
        if not _is_discord_proxy(url):
            raise ImageTranslationError("That link is not an image I can read.")

        try:
            async with (
                httpx.AsyncClient(timeout=httpx.Timeout(10.0), follow_redirects=False) as client,
                client.stream("GET", url) as response,
            ):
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
        language_set = await asyncio.to_thread(
            ocr.resolve_languages,
            self.settings.ocr_languages,
            source_lang or "auto",
            self.settings.tesseract_binary,
        )
        boxes = await asyncio.to_thread(ocr.read_text, image, language_set, self.settings.tesseract_binary)
        if not boxes:
            raise ImageTranslationError("I could not find any text in that image.")

        detected = await self._translate_boxes(boxes, target_lang, source_lang)
        target_code = self.translation.get_language_code(target_lang) or "en"
        rendered = await asyncio.to_thread(images.render, image, boxes, target_code)

        self.logger.info(
            "Image translated",
            source_lang=detected or source_lang,
            target_lang=target_lang,
            boxes=len(boxes),
            ocr_languages=language_set,
            output_bytes=len(rendered),
        )
        source = detected if (source_lang or "auto").lower() == "auto" else source_lang
        return ImageTranslationResult(
            image=rendered,
            source_name=self.translation.get_language_name(source or "auto"),
            target_name=self.translation.get_language_name(target_lang),
        )

    async def _translate_boxes(self, boxes: list[ocr.TextBox], target_lang: str, source_lang: str) -> str:
        """One request for the whole image; per box only when the line mapping comes back wrong."""
        joined = "\n".join(box.text.replace("\n", " ") for box in boxes)
        detected = ""

        for attempt in range(2):
            result, detected = await self.translation.translate_with_source(joined, target_lang, source_lang)
            if result.startswith("Error:"):
                if attempt == 0:
                    await asyncio.sleep(1)
                    continue
                raise ImageTranslationError("Google Translate is not responding right now.")
            lines = result.splitlines()
            if len(lines) == len(boxes):
                for box, line in zip(boxes, lines, strict=True):
                    box.translated = line.strip()
                return detected
            break

        # The batch came back with a different number of lines; fall back to one call per box.
        for box in boxes:
            box.translated, box_detected = await self.translation.translate_with_source(box.text, target_lang, source_lang)
            detected = detected or box_detected
        if all(box.translated.startswith("Error:") for box in boxes):
            raise ImageTranslationError("Google Translate is not responding right now.")
        return detected
