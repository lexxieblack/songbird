"""Resolve a language name or code to a pycountry entry."""

from typing import Any

from pycountry import languages


def find_language(value: str) -> Any | None:
    """Exact alpha_2, then alpha_3, then a name lookup.

    ``languages.lookup("en")`` finds the unrelated language named "En", so the
    two-letter code must be tried first.
    """
    text = value.strip()
    code = text.lower()
    if len(code) in (2, 3):
        for field in ("alpha_2", "alpha_3"):
            language = languages.get(**{field: code})
            if language is not None:
                return language
    try:
        return languages.lookup(text)
    except LookupError:
        return None
