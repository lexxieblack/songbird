import httpx
import pytest
import respx

from songbird.config import Settings
from songbird.models.exception import SearchError
from songbird.services.search import SearchService, normalise_site

URL = "https://api.search.brave.com/res/v1/web/search"


def _payload(*results: dict[str, str]) -> dict[str, object]:
    return {"web": {"results": list(results)}}


def _result(title: str, url: str, description: str = "") -> dict[str, str]:
    return {"title": title, "url": url, "description": description}


@pytest.fixture
def service(settings: Settings) -> SearchService:
    return SearchService(settings)


async def test_search_maps_results_and_sends_plain_text_params(service: SearchService, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(URL).mock(
        return_value=httpx.Response(200, json=_payload(_result("Jaina Proudmoore", "https://www.wowhead.com/jaina", "A page"))),
    )

    results = await service.search("wowhead jaina proudmoore")

    assert [(result.title, result.url, result.description) for result in results] == [
        ("Jaina Proudmoore", "https://www.wowhead.com/jaina", "A page")
    ]
    request = route.calls[0].request
    assert request.url.params["q"] == "wowhead jaina proudmoore"
    assert request.url.params["count"] == "5"
    assert request.url.params["text_decorations"] == "false"
    assert request.headers["X-Subscription-Token"] == "test-search-key"


async def test_search_strips_markup_and_clips_long_descriptions(service: SearchService, respx_mock: respx.MockRouter) -> None:
    long_description = "&quot;Jaina&quot; " + "word " * 60
    respx_mock.get(URL).mock(
        return_value=httpx.Response(200, json=_payload(_result("Jaina", "https://example.com/j", long_description))),
    )

    results = await service.search("jaina")

    assert '"Jaina"' in results[0].description
    assert len(results[0].description) <= 201
    assert results[0].description.endswith("…")


async def test_search_defuses_markup_a_scraped_result_could_carry(service: SearchService, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(URL).mock(
        return_value=httpx.Response(
            200,
            json=_payload(
                _result("```python joke", "https://example.com/a", "Click [here](https://evil.example)"),
                _result("Broken", "https://example.com/>@everyone"),
            ),
        ),
    )

    results = await service.search("jaina")

    assert len(results) == 1
    assert "`" not in results[0].title
    assert "](" not in results[0].description


async def test_search_filters_by_site_and_normalises_the_domain(service: SearchService, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(URL).mock(
        return_value=httpx.Response(
            200,
            json=_payload(
                _result("Other", "https://example.com/a"),
                _result("Jaina", "https://www.wowhead.com/jaina"),
                _result("Nested", "https://ptr.wowhead.com/jaina"),
            ),
        ),
    )

    results = await service.search("jaina", site="https://www.wowhead.com/jaina")

    assert [result.url for result in results] == ["https://www.wowhead.com/jaina", "https://ptr.wowhead.com/jaina"]
    assert route.calls[0].request.url.params["count"] == "20"


async def test_search_returns_empty_list_when_nothing_ranks(service: SearchService, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(URL).mock(return_value=httpx.Response(200, json={"web": {}}))

    assert await service.search("nothing here") == []


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (429, "429"),
        (401, "401"),
        (500, "500"),
    ],
)
async def test_error_statuses_raise_search_error(
    service: SearchService, respx_mock: respx.MockRouter, status: int, message: str
) -> None:
    respx_mock.get(URL).mock(return_value=httpx.Response(status))

    with pytest.raises(SearchError, match=message):
        await service.search("jaina")


async def test_malformed_json_raises_search_error(service: SearchService, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(URL).mock(return_value=httpx.Response(200, content=b"not json"))

    with pytest.raises(SearchError):
        await service.search("jaina")


async def test_timeout_raises_search_error(service: SearchService, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(URL).mock(side_effect=httpx.ConnectTimeout("timed out"))

    with pytest.raises(SearchError):
        await service.search("jaina")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        ("wowhead.com", "wowhead.com"),
        ("https://www.wowhead.com/jaina", "wowhead.com"),
        ("WWW.Example.COM/path", "example.com"),
        ("www.", "www"),
        ("wowhead.com/jaina stale", "wowhead.com"),
    ],
)
def test_normalise_site(raw: str | None, expected: str | None) -> None:
    assert normalise_site(raw) == expected
