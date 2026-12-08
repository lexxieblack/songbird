import re

import tldextract

# Empty suffix_list_urls: use the bundled snapshot and never fetch the list on the event loop.
_EXTRACT = tldextract.TLDExtract(suffix_list_urls=())

# Links wrapped in <> are intentionally embed-suppressed by the author.
_URL_PATTERN = r"(?<!<)https?://[^<>\s]+"

_TRAILING_PUNCTUATION = ".,;:!?'\"}"
_TRAILING_MARKDOWN = "*_~`"


def _trim_url(url: str) -> str:
    """Drop prose punctuation and markdown wrappers, but keep balanced brackets."""
    while url:
        if url[-1] in _TRAILING_PUNCTUATION or url[-1] in _TRAILING_MARKDOWN:
            url = url[:-1]
            continue
        if url[-1] == ")" and url.count(")") > url.count("("):
            url = url[:-1]
            continue
        if url[-1] == "]" and url.count("]") > url.count("["):
            url = url[:-1]
            continue
        break
    return url


def extract_urls(text: str) -> list[str]:
    # Trailing sentence punctuation belongs to the prose, not the URL.
    return [_trim_url(url) for url in re.findall(_URL_PATTERN, text)]


def domain_of(url: str) -> str:
    ext = _EXTRACT(url)
    return f"{ext.domain}.{ext.suffix}"
