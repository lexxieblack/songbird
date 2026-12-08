"""URL extraction from chat text."""

from songbird.utils.urls import extract_urls


def test_extract_urls_finds_http_and_https_links() -> None:
    text = "look at http://a.example/x and https://b.example/y?q=1"

    assert extract_urls(text) == ["http://a.example/x", "https://b.example/y?q=1"]


def test_extract_urls_ignores_links_wrapped_in_angle_brackets() -> None:
    text = "hidden <https://example.com/a> shown https://example.com/b"

    assert extract_urls(text) == ["https://example.com/b"]


def test_extract_urls_strips_trailing_sentence_punctuation() -> None:
    # Regression: `https://x.com/user/status/123.` was fixed as if the dot were part of the URL.
    text = 'see https://example.com/a. or https://example.com/b, (https://example.com/c) "https://example.com/d"'

    assert extract_urls(text) == [
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/c",
        "https://example.com/d",
    ]


def test_extract_urls_strips_markdown_link_closing_paren() -> None:
    assert extract_urls("[text](https://example.com/a)") == ["https://example.com/a"]


def test_extract_urls_strips_markdown_wrappers() -> None:
    assert extract_urls("**https://example.com/a**") == ["https://example.com/a"]
    assert extract_urls("`https://example.com/b`") == ["https://example.com/b"]
    assert extract_urls("~~https://example.com/c~~") == ["https://example.com/c"]


def test_extract_urls_keeps_balanced_brackets() -> None:
    assert extract_urls("see https://en.wikipedia.org/wiki/Foo_(bar)") == ["https://en.wikipedia.org/wiki/Foo_(bar)"]
