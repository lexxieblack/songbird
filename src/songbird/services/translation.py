import html
from typing import cast

import httpx
from pycountry import languages
from structlog import BoundLogger

from songbird.config import TranslationSettings
from songbird.models.translation import TranslationError
from songbird.utils.logging import get_logger

_ENDPOINT = "https://translation.googleapis.com/language/translate/v2"


class TranslationService:
    def __init__(self, settings: TranslationSettings, logger: BoundLogger | None = None) -> None:
        self.settings = settings
        self.logger = logger or get_logger(__name__)
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(10.0))

    def get_language_code(self, language: str) -> str | None:
        try:
            lang_code = languages.lookup(language)
            return lang_code.alpha_2  # type: ignore[no-any-return]
        except (LookupError, AttributeError):
            return None

    def get_language_name(self, language: str) -> str:
        try:
            if len(language) == 2:
                lang = languages.get(alpha_2=language)
                return lang.name if lang else language
            return languages.lookup(language).name  # type: ignore[no-any-return]
        except LookupError:
            return language

    async def close(self) -> None:
        await self._client.aclose()

    async def translate(
        self,
        text: str,
        target_lang: str,
        source_lang: str,
    ) -> str:
        translated_text, _ = await self.translate_with_source(text, target_lang, source_lang)
        return translated_text

    async def translate_with_source(
        self,
        text: str,
        target_lang: str,
        source_lang: str,
    ) -> tuple[str, str]:
        sl = self.get_language_code(source_lang) or "auto"
        tl = self.get_language_code(target_lang)
        if not tl:
            self.logger.warning("Translation target language not supported", target_lang=target_lang)
            return "Error: target language not supported", sl

        try:
            translations, detected = await self._request([text], tl, None if sl == "auto" else sl)
        except TranslationError as e:
            self.logger.exception("Failed to translate text", error=e)
            return "Error: failed to translate text", sl

        self.logger.info(
            "Translation successful",
            source_lang=source_lang,
            target_lang=target_lang,
            text_length=len(text),
        )
        return translations[0], detected or sl

    async def translate_batch(
        self,
        texts: list[str],
        target_lang: str,
        source_lang: str = "auto",
    ) -> tuple[list[str], str]:
        """Translate several strings in one request; results come back in the same order."""
        tl = self.get_language_code(target_lang)
        if not tl:
            raise TranslationError("That target language is not supported.")

        sl: str | None = None
        if (source_lang or "auto").lower() != "auto":
            sl = self.get_language_code(source_lang)
            if sl is None:
                raise TranslationError(f"'{source_lang}' is not a language I can translate from.")

        translations, detected = await self._request(texts, tl, sl)
        self.logger.info(
            "Translation successful",
            source_lang=source_lang,
            target_lang=target_lang,
            text_length=sum(len(text) for text in texts),
            blocks=len(texts),
        )
        return translations, detected or sl or "auto"

    async def _request(self, texts: list[str], target: str, source: str | None) -> tuple[list[str], str]:
        form: dict[str, str | list[str]] = {
            "q": texts,
            "target": target,
            "format": "text",
        }
        if source is not None:
            form["source"] = source

        try:
            response = await self._client.post(_ENDPOINT, params={"key": self.settings.api_key}, data=form)
        except httpx.HTTPError as e:
            raise TranslationError("Google Translate is not responding right now.") from e

        if response.status_code != 200:
            self.logger.error(
                "Google Translate request failed",
                status=response.status_code,
                body=response.text[:200],
            )
            raise TranslationError("Google Translate is not responding right now.")

        try:
            payload = response.json()
        except ValueError as e:
            raise TranslationError("Google Translate returned an unexpected response.") from e

        translations = cast("list[dict[str, str]]", payload.get("data", {}).get("translations", []))
        if len(translations) != len(texts):
            raise TranslationError("Google Translate returned an unexpected response.")

        detected = translations[0].get("detectedSourceLanguage", "") if translations else ""
        return [html.unescape(item["translatedText"]) for item in translations], detected
