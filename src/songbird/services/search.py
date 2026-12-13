import html
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel
from structlog import BoundLogger

from songbird.models.exception import SearchError
from songbird.utils.logging import get_logger

if TYPE_CHECKING:
    from songbird.config import Settings

_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"
_SNIPPET_CHARS = 200
_MAX_TITLE_CHARS = 100
# Brave caps `count` at 20; over-fetch when filtering by site so a narrow domain still fills the reply.
_MAX_FETCH = 20


class SearchResult(BaseModel):
    title: str
    url: str
    description: str = ""


def _clean(text: str, limit: int) -> str:
    """Collapse a scraped title or snippet and defuse the markup Discord would act on.

    A backtick run becomes a code block in `split_message`, and `](` turns a snippet into a
    masked link, so both are neutralised rather than trusted.
    """
    collapsed = " ".join(html.unescape(text).split()).replace("`", "'").replace("](", "] (")
    if len(collapsed) <= limit:
        return collapsed
    clipped = collapsed[:limit]
    if (space := clipped.rfind(" ")) > 0:
        clipped = clipped[:space]
    return clipped.rstrip(" ,.;:") + "…"


def _host_matches(url: str, site: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == site or host.endswith(f".{site}")


def normalise_site(site: str | None) -> str | None:
    """Turn 'https://www.wowhead.com/foo' into a bare 'wowhead.com' for hostname matching."""
    if not site:
        return None
    value = site.strip().lower()
    host = urlparse(value).hostname if "://" in value else (value.split() or [""])[0].split("/")[0]
    value = (host or "").strip(".")
    if value.startswith("www."):
        value = value[4:]
    return value or None


def _clean_url(value: object) -> str | None:
    """Keep http(s) URLs that cannot break out of the `<url>` wrapper in a reply."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if any(character in url for character in "<> \n\t"):
        return None
    return url if url.startswith(("http://", "https://")) else None


def _parse_results(payload: Any) -> list[SearchResult]:
    web = payload.get("web") if isinstance(payload, dict) else None
    items = web.get("results") if isinstance(web, dict) else None
    if not isinstance(items, list):
        return []

    results: list[SearchResult] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = _clean_url(item.get("url"))
        if url is None:
            continue
        title = item.get("title")
        description = item.get("description")
        clean_title = _clean(title, _MAX_TITLE_CHARS) if isinstance(title, str) else ""
        results.append(
            SearchResult(
                title=clean_title or (urlparse(url).hostname or url),
                url=url,
                description=_clean(description, _SNIPPET_CHARS) if isinstance(description, str) else "",
            )
        )
    return results


class SearchService:
    def __init__(self, settings: "Settings", logger: BoundLogger | None = None) -> None:
        self._api_key = settings.search.api_key
        self._count = settings.search.results_count
        self._country = settings.search.country
        self._logger = logger or get_logger(__name__)
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(float(settings.search.timeout_seconds)))

    async def close(self) -> None:
        await self._client.aclose()

    async def search(self, query: str, *, site: str | None = None) -> list[SearchResult]:
        site = normalise_site(site)
        params: dict[str, Any] = {
            "q": query,
            "count": self._count if site is None else _MAX_FETCH,
            "text_decorations": "false",
            "result_filter": "web",
        }
        if self._country is not None:
            params["country"] = self._country

        headers = {"Accept": "application/json", "X-Subscription-Token": self._api_key}

        try:
            response = await self._client.get(_SEARCH_URL, params=params, headers=headers)
        except httpx.HTTPError as e:
            self._logger.exception("Search request failed", query=query, site=site, error=e)
            raise SearchError() from e

        if response.is_error:
            self._logger.error("Search request rejected", query=query, site=site, status_code=response.status_code)
            raise SearchError(f"Brave returned {response.status_code}")

        try:
            results = _parse_results(response.json())
        except ValueError as e:
            self._logger.exception("Search response was not JSON", query=query, site=site, error=e)
            raise SearchError() from e

        if site is not None:
            results = [result for result in results if _host_matches(result.url, site)]

        results = results[: self._count]
        self._logger.info("Search completed", query=query, site=site, results=len(results))
        return results
