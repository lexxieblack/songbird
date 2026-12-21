from typing import Any, cast

import httpx
import pytest
import respx
from PIL import Image

from songbird.config import TranslationSettings
from songbird.models.image_translation import ImageTranslationError
from songbird.models.ocr import Box, TextLine, TextParagraph, TextWord
from songbird.models.translation import TranslationError
from songbird.services.image_translation import ImageTranslationService


def _paragraph(text: str, index: int) -> TextParagraph:
    top = 10.0 + index * 30
    box = Box(left=10.0, top=top, right=90.0, bottom=top + 20)
    line = TextLine(words=[TextWord(text=text, box=box, confidence=95.0)], box=box, text=text)
    return TextParagraph(lines=[line], box=box, text=text)


def _paragraphs() -> list[TextParagraph]:
    return [_paragraph("Hello", 0), _paragraph("world", 1)]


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
    monkeypatch.setattr("songbird.services.image_translation.ocr.read_text", lambda _image, _langs, _binary: _paragraphs())
    monkeypatch.setattr("songbird.services.image_translation.images.render", lambda _image, _paragraphs, _language: b"rendered")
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


async def test_translate_sends_one_translation_per_paragraph(
    service: tuple[ImageTranslationService, FakeTranslation],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance, translation = service
    first_box = Box(left=10, top=10, right=90, bottom=30)
    second_box = Box(left=10, top=40, right=90, bottom=60)
    paragraph = TextParagraph(
        lines=[
            TextLine(words=[TextWord(text="Hello", box=first_box)], box=first_box, text="Hello"),
            TextLine(words=[TextWord(text="world", box=second_box)], box=second_box, text="world"),
        ],
        box=Box(left=10, top=10, right=90, bottom=60),
        text="Hello world",
    )
    monkeypatch.setattr("songbird.services.image_translation.ocr.read_text", lambda _image, _langs, _binary: [paragraph])
    rendered: list[TextParagraph] = []

    def fake_render(_image: Image.Image, paragraphs: list[TextParagraph], _language: str) -> bytes:
        rendered.extend(paragraphs)
        return b"rendered"

    monkeypatch.setattr("songbird.services.image_translation.images.render", fake_render)

    await instance.translate(b"image-bytes", "german")

    assert translation.batches == [["Hello world"]]
    assert paragraph.translated == "Hallo"
    assert rendered == [paragraph]


async def test_translate_refines_an_auto_language_to_one_pack(
    service: tuple[ImageTranslationService, FakeTranslation],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance, translation = service
    translation.src = "sv"
    seen_languages: list[str] = []

    def fake_read(_image: Image.Image, language_set: str, _binary: str) -> list[TextParagraph]:
        seen_languages.append(language_set)
        return [_paragraph("Swedish guess" if language_set == "swe" else "English guess", 0)]

    monkeypatch.setattr("songbird.services.image_translation.ocr.resolve_languages", lambda *_args: "eng+swe")
    monkeypatch.setattr("songbird.services.image_translation.ocr.read_text", fake_read)

    result = await instance.translate(b"image-bytes", "german")

    assert seen_languages == ["eng", "swe"]
    assert translation.batches == [["English guess"], ["Swedish guess"]]
    assert result.source_name == "Swedish"


async def test_translate_skips_refinement_when_the_primary_pack_matches(
    service: tuple[ImageTranslationService, FakeTranslation],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance, translation = service
    translation.src = "en"
    seen_languages: list[str] = []

    def fake_read(_image: Image.Image, language_set: str, _binary: str) -> list[TextParagraph]:
        seen_languages.append(language_set)
        return [_paragraph("Hello world", 0)]

    monkeypatch.setattr("songbird.services.image_translation.ocr.resolve_languages", lambda *_args: "eng+swe")
    monkeypatch.setattr("songbird.services.image_translation.ocr.read_text", fake_read)

    await instance.translate(b"image-bytes", "german")

    assert seen_languages == ["eng"]
    assert translation.batches == [["Hello world"]]


async def test_translate_falls_back_to_the_full_language_set_when_primary_is_weak(
    service: tuple[ImageTranslationService, FakeTranslation],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance, translation = service
    translation.src = "ja"
    seen_languages: list[str] = []

    def fake_read(_image: Image.Image, language_set: str, _binary: str) -> list[TextParagraph]:
        seen_languages.append(language_set)
        return [] if language_set == "eng" else [_paragraph("Japanese guess", 0)]

    monkeypatch.setattr("songbird.services.image_translation.ocr.resolve_languages", lambda *_args: "eng+jpn")
    monkeypatch.setattr("songbird.services.image_translation.ocr.read_text", fake_read)

    await instance.translate(b"image-bytes", "german")

    assert seen_languages == ["eng", "eng+jpn", "jpn"]
    assert translation.batches == [["Japanese guess"]]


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
