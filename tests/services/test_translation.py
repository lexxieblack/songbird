from collections.abc import AsyncIterator
from urllib.parse import parse_qs

import httpx
import pytest
import respx

from songbird.config import TranslationSettings
from songbird.models.translation import TranslationError
from songbird.services.translation import TranslationService

ENDPOINT = "https://translation.googleapis.com/language/translate/v2"


@pytest.fixture
async def service() -> AsyncIterator[TranslationService]:
    translation = TranslationService(TranslationSettings(api_key="test-key"))
    yield translation
    await translation.close()


def _payload(*translations: dict[str, str]) -> dict[str, object]:
    return {"data": {"translations": list(translations)}}


def _form(request: httpx.Request) -> dict[str, list[str]]:
    return parse_qs(request.content.decode())


def test_language_code_lookup(service: TranslationService) -> None:
    assert service.get_language_code("English") == "en"
    assert service.get_language_code("ja") == "ja"
    assert service.get_language_code("en") == "en"
    assert service.get_language_code("EN") == "en"
    assert service.get_language_code("ko") == "ko"
    assert service.get_language_code("hu") == "hu"
    assert service.get_language_code("Notalanguage") is None
    assert service.get_language_code("Klingon") is None


def test_language_name_lookup(service: TranslationService) -> None:
    assert service.get_language_name("en") == "English"
    assert service.get_language_name("German") == "German"
    assert service.get_language_name("zz") == "zz"
    assert service.get_language_name("Klingon") == "Klingon"
    assert service.get_language_name("NotALanguage") == "NotALanguage"


async def test_translate_posts_text_codes_and_key(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(ENDPOINT).mock(
        return_value=httpx.Response(200, json=_payload({"translatedText": "Hallo", "detectedSourceLanguage": "en"}))
    )

    assert await service.translate("hello", "German", "English") == "Hallo"

    form = _form(route.calls[0].request)
    assert form["q"] == ["hello"]
    assert form["target"] == ["de"]
    assert form["source"] == ["en"]
    assert form["format"] == ["text"]
    assert route.calls[0].request.url.params["key"] == "test-key"


async def test_translate_unknown_source_falls_back_to_auto(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(ENDPOINT).mock(
        return_value=httpx.Response(200, json=_payload({"translatedText": "Hallo", "detectedSourceLanguage": "de"}))
    )

    assert await service.translate_with_source("hello", "German", "Notalanguage") == ("Hallo", "de")

    assert "source" not in _form(route.calls[0].request)


async def test_translate_rejects_unknown_target(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    with pytest.raises(TranslationError, match="not supported"):
        await service.translate("hello", "Notalanguage", "English")

    assert len(respx_mock.calls) == 0


async def test_translate_failure_raises(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(ENDPOINT).mock(return_value=httpx.Response(500, text="upstream down"))

    with pytest.raises(TranslationError, match="not responding"):
        await service.translate("hello", "German", "English")


async def test_translate_unescapes_html_entities(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(ENDPOINT).mock(
        return_value=httpx.Response(200, json=_payload({"translatedText": "It&#39;s fine", "detectedSourceLanguage": "en"}))
    )

    assert await service.translate("Es ist okay", "English", "German") == "It's fine"


async def test_translate_batch_sends_one_request_in_order(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(ENDPOINT).mock(
        return_value=httpx.Response(
            200,
            json=_payload(
                {"translatedText": "Hallo", "detectedSourceLanguage": "en"},
                {"translatedText": "Welt", "detectedSourceLanguage": "en"},
            ),
        )
    )

    translations, detected = await service.translate_batch(["Hello", "world"], "German")

    assert translations == ["Hallo", "Welt"]
    assert detected == "en"
    form = _form(route.calls[0].request)
    assert form["q"] == ["Hello", "world"]
    assert "source" not in form


async def test_translate_batch_passes_an_explicit_source(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(ENDPOINT).mock(
        return_value=httpx.Response(200, json=_payload({"translatedText": "Hallo", "detectedSourceLanguage": "sv"}))
    )

    await service.translate_batch(["Hej"], "English", "swedish")

    assert _form(route.calls[0].request)["source"] == ["sv"]


async def test_translate_batch_rejects_a_short_response(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(ENDPOINT).mock(
        return_value=httpx.Response(200, json=_payload({"translatedText": "Hallo", "detectedSourceLanguage": "en"}))
    )

    with pytest.raises(TranslationError, match="unexpected response"):
        await service.translate_batch(["Hello", "world"], "German")


async def test_translate_network_error_raises_translation_error(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(ENDPOINT).mock(side_effect=httpx.ConnectError("offline"))

    with pytest.raises(TranslationError, match="not responding"):
        await service.translate("hello", "German", "English")


async def test_translate_batch_raises_on_failure(
    service: TranslationService,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(ENDPOINT).mock(return_value=httpx.Response(403, text="quota exceeded"))

    with pytest.raises(TranslationError, match="not responding"):
        await service.translate_batch(["Hello"], "German")
