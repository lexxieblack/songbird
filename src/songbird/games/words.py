"""Lazy, cached loading for the daily transmission word lists."""

import re
from importlib.resources import files
from pathlib import Path

_WORD_PACKAGE = "songbird.games.data"
_WORD_PATTERN = re.compile(r"[a-z]{5}")
_CACHE: dict[Path, tuple[str, ...]] = {}


class WordListNotFoundError(FileNotFoundError):
    """A configured word list could not be resolved."""


def _resolve(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_absolute():
        return candidate
    return Path(str(files(_WORD_PACKAGE).joinpath(str(path))))


def load_words(path: str | Path) -> tuple[str, ...]:
    """Load one list, lowercased, deduplicated, and validated as five ASCII letters."""
    resolved = _resolve(path)
    cached = _CACHE.get(resolved)
    if cached is not None:
        return cached

    try:
        text = resolved.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise WordListNotFoundError(f"Word list not found: {path}") from error

    words: list[str] = []
    seen: set[str] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        word = line.strip().lower()
        if not word:
            continue
        if not _WORD_PATTERN.fullmatch(word):
            raise ValueError(f"{resolved}:{number}: expected a five-letter word, got {line!r}")
        if word not in seen:
            seen.add(word)
            words.append(word)

    if not words:
        raise ValueError(f"{resolved}: word list is empty")

    loaded = tuple(words)
    _CACHE[resolved] = loaded
    return loaded


def load_word_lists(answer_list: str, allowed_list: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Load both lists and prove every answer is also an allowed guess."""
    answers = load_words(answer_list)
    allowed = load_words(allowed_list)
    missing = sorted(set(answers) - set(allowed))
    if missing:
        raise ValueError(f"answers missing from the allowed list: {', '.join(missing[:10])}")
    return answers, allowed


def clear_cache() -> None:
    _CACHE.clear()
