from typing import Any, cast

import httpx
import pytest
import respx
from PIL import Image

from songbird.config import TranslationSettings
from songbird.models.image_translation import ImageTranslationError
from songbird.models.translation import TranslationError
from songbird.services.image_translation import ImageTranslationService
from songbird.utils.ocr import TextBox

_BOXES = [
    TextBox(top=10, left=10, bottom=30, right=90, text="Hello"),
    TextBox(top=40, left=10, bottom=60, right=90, text="world"),
]


class FakeTranslation:
    def __init__(self, translated: list[str] | None = None, src: str = "ja") -> None:
        self.translated = translated or ["Hallo", "Welt"]
        self.src = src
        self.batches: list[list[str]] = []
        self.sources: list[str] = []
        self.error: TranslationError | None = None

    async def translate_batch(self, texts: list[str], _target_lang: str, source_lang: str) -> tuple[list[str], str]:
        self.batches.append(texts)
        self.sources.append(source_lang)
        if self.error is not None:
            raise self.error
        return self.translated[: len(texts)], self.src

    def get_language_code(self, language: str) -> str | None:
        return {"english": "en", "german": "de", "japanese": "ja", "swedish": "sv"}.get(language)

    def get_language_name(self, language: str) -> str:
        return {
            "en": "English",
            "de": "German",
            "ja": "Japanese",
            "sv": "Swedish",
            "auto": "auto",
            "english": "English",
            "german": "German",
            "swedish": "Swedish",
        }.get(language, language)


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> tuple[ImageTranslationService, FakeTranslation]:
    translation = FakeTranslation()
    instance = ImageTranslationService(cast(Any, translation), TranslationSettings(api_key="test-key"))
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

    assert translation.batches == [["Hello", "world"]]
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


async def test_translate_rejects_an_unsupported_target(
    service: tuple[ImageTranslationService, FakeTranslation],
) -> None:
    instance, translation = service

    with pytest.raises(ImageTranslationError, match="not a language"):
        await instance.translate(b"image-bytes", "klingon")

    assert translation.batches == []


async def test_translate_rejects_an_oversized_image() -> None:
    instance = ImageTranslationService(
        cast(Any, FakeTranslation()),
        TranslationSettings(api_key="test-key", max_image_bytes=10),
    )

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
) -> None:
    instance, translation = service
    translation.error = TranslationError("upstream down")

    with pytest.raises(ImageTranslationError, match="not responding"):
        await instance.translate(b"image-bytes", "german")


async def test_translate_rejects_an_unchanged_result(
    service: tuple[ImageTranslationService, FakeTranslation],
) -> None:
    instance, translation = service
    translation.translated = ["Hello", "world"]
    translation.src = "en"

    with pytest.raises(ImageTranslationError, match="original text"):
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
    assert translation.batches == [["Hello", "world"]]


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


async def test_translate_url_reports_a_failed_download(
    service: tuple[ImageTranslationService, FakeTranslation],
    respx_mock: respx.MockRouter,
) -> None:
    instance, _ = service
    respx_mock.get(URL).mock(return_value=httpx.Response(404))

    with pytest.raises(ImageTranslationError, match="could not download"):
        await instance.translate_url(URL, "german")


async def test_translate_url_reports_a_network_error(
    service: tuple[ImageTranslationService, FakeTranslation],
    respx_mock: respx.MockRouter,
) -> None:
    instance, _ = service
    respx_mock.get(URL).mock(side_effect=httpx.ConnectError("offline"))

    with pytest.raises(ImageTranslationError, match="could not download"):
        await instance.translate_url(URL, "german")


async def test_translate_url_rejects_an_oversized_download(respx_mock: respx.MockRouter) -> None:
    instance = ImageTranslationService(
        cast(Any, FakeTranslation()),
        TranslationSettings(api_key="test-key", max_image_bytes=5),
    )
    respx_mock.get(URL).mock(return_value=httpx.Response(200, headers={"content-type": "image/png"}, content=b"0123456789"))

    with pytest.raises(ImageTranslationError, match="larger than"):
        await instance.translate_url(URL, "german")
