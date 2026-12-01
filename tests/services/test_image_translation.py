from typing import Any, cast
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from PIL import Image

from songbird.config import TranslationSettings
from songbird.models.image_translation import ImageTranslationError
from songbird.services.image_translation import ImageTranslationService
from songbird.utils.ocr import TextBox

_BOXES = [
    TextBox(top=10, left=10, bottom=30, right=90, text="Hello"),
    TextBox(top=40, left=10, bottom=60, right=90, text="world"),
]


class FakeTranslation:
    def __init__(self, batch: str = "Hallo\nWelt", src: str = "ja", per_box: dict[str, str] | None = None) -> None:
        self.batch = batch
        self.src = src
        self.per_box = per_box or {}
        self.calls: list[str] = []
        self.sources: list[str] = []

    async def translate_with_source(self, text: str, _target_lang: str, source_lang: str) -> tuple[str, str]:
        self.calls.append(text)
        self.sources.append(source_lang)
        if text in self.per_box:
            return self.per_box[text], self.src
        return self.batch, self.src

    def get_language_code(self, language: str) -> str | None:
        return {"english": "en", "german": "de", "japanese": "ja"}.get(language)

    def get_language_name(self, language: str) -> str:
        return {
            "en": "English",
            "de": "German",
            "ja": "Japanese",
            "auto": "auto",
            "english": "English",
            "german": "German",
            "swedish": "Swedish",
        }.get(language, language)


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> tuple[ImageTranslationService, FakeTranslation]:
    translation = FakeTranslation()
    instance = ImageTranslationService(cast(Any, translation), TranslationSettings())
    monkeypatch.setattr("songbird.services.image_translation.images.load_image", lambda _data, _side: Image.new("RGB", (100, 80)))
    monkeypatch.setattr("songbird.services.image_translation.ocr.read_text", lambda _image, _langs, _binary: list(_BOXES))
    monkeypatch.setattr("songbird.services.image_translation.images.render", lambda _image, _boxes, _language: b"rendered")
    monkeypatch.setattr(
        "songbird.services.image_translation.ocr.resolve_languages",
        lambda _configured, _source, _binary: "eng",
    )
    return instance, translation


async def test_translate_sends_one_batched_request(
    service: tuple[ImageTranslationService, FakeTranslation],
) -> None:
    instance, translation = service

    result = await instance.translate(b"image-bytes", "german")

    assert translation.calls == ["Hello\nworld"]
    assert translation.sources == ["auto"]
    assert result.image == b"rendered"
    assert result.source_name == "Japanese"
    assert result.target_name == "German"


async def test_translate_uses_the_detected_source_language(
    service: tuple[ImageTranslationService, FakeTranslation],
) -> None:
    instance, _ = service

    result = await instance.translate(b"image-bytes", "english", source_lang="auto")

    assert result.source_name == "Japanese"


async def test_translate_uses_the_explicit_source_language(
    service: tuple[ImageTranslationService, FakeTranslation],
) -> None:
    instance, translation = service
    translation.src = "en"

    result = await instance.translate(b"image-bytes", "english", source_lang="swedish")

    assert translation.sources == ["swedish"]
    assert result.source_name == "Swedish"
    assert result.target_name == "English"


async def test_translate_falls_back_to_per_box_when_the_line_count_mismatches(
    service: tuple[ImageTranslationService, FakeTranslation],
) -> None:
    instance, translation = service
    translation.batch = "one line"
    translation.per_box = {"Hello": "Hallo", "world": "Welt"}

    await instance.translate(b"image-bytes", "german")

    assert translation.calls == ["Hello\nworld", "Hello", "world"]


async def test_translate_rejects_an_unsupported_target(
    service: tuple[ImageTranslationService, FakeTranslation],
) -> None:
    instance, translation = service

    with pytest.raises(ImageTranslationError, match="not a language"):
        await instance.translate(b"image-bytes", "klingon")

    assert translation.calls == []


async def test_translate_rejects_an_oversized_image() -> None:
    instance = ImageTranslationService(cast(Any, FakeTranslation()), TranslationSettings(max_image_bytes=10))

    with pytest.raises(ImageTranslationError, match="larger than"):
        await instance.translate(b"x" * 11, "german")


async def test_translate_reports_when_no_text_is_found(
    service: tuple[ImageTranslationService, FakeTranslation],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance, _ = service
    monkeypatch.setattr("songbird.services.image_translation.ocr.read_text", lambda _image, _langs, _binary: [])

    with pytest.raises(ImageTranslationError, match="any text"):
        await instance.translate(b"image-bytes", "german")


async def test_translate_reports_a_failing_translator(
    service: tuple[ImageTranslationService, FakeTranslation],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance, translation = service
    translation.batch = "Error: failed to translate text"
    monkeypatch.setattr("songbird.services.image_translation.asyncio.sleep", AsyncMock())

    with pytest.raises(ImageTranslationError, match="not responding"):
        await instance.translate(b"image-bytes", "german")


URL = "https://media.discordapp.net/attachments/1/2/screenshot.png"


async def test_translate_url_downloads_through_the_discord_proxy(
    service: tuple[ImageTranslationService, FakeTranslation],
    respx_mock: respx.MockRouter,
) -> None:
    instance, translation = service
    respx_mock.get(URL).mock(return_value=httpx.Response(200, headers={"content-type": "image/png"}, content=b"image-bytes"))

    result = await instance.translate_url(URL, "german")

    assert result.image == b"rendered"
    assert translation.calls == ["Hello\nworld"]


async def test_translate_url_rejects_a_foreign_host(
    service: tuple[ImageTranslationService, FakeTranslation],
) -> None:
    instance, _ = service

    with pytest.raises(ImageTranslationError, match="not an image"):
        await instance.translate_url("https://evil.example.com/x.png", "german")


async def test_translate_url_rejects_non_image_content(
    service: tuple[ImageTranslationService, FakeTranslation],
    respx_mock: respx.MockRouter,
) -> None:
    instance, _ = service
    respx_mock.get(URL).mock(return_value=httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html></html>"))

    with pytest.raises(ImageTranslationError, match="not an image"):
        await instance.translate_url(URL, "german")


async def test_translate_url_rejects_an_oversized_download(respx_mock: respx.MockRouter) -> None:
    instance = ImageTranslationService(cast(Any, FakeTranslation()), TranslationSettings(max_image_bytes=5))
    respx_mock.get(URL).mock(return_value=httpx.Response(200, headers={"content-type": "image/png"}, content=b"0123456789"))

    with pytest.raises(ImageTranslationError, match="larger than"):
        await instance.translate_url(URL, "german")
