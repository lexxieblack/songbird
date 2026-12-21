"""Lazy, cached loading for the shipped word lists."""

from collections.abc import Collection
from importlib.resources import files
from pathlib import Path

_WORD_PACKAGE = "songbird.games.data"
_DEFAULT_LENGTHS = frozenset({5})
_CACHE: dict[tuple[Path, frozenset[int]], tuple[str, ...]] = {}


class WordListNotFoundError(FileNotFoundError):
    """A configured word list could not be resolved."""


def _resolve(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_absolute():
        return candidate
    return Path(str(files(_WORD_PACKAGE).joinpath(str(path))))


def _expected(lengths: frozenset[int]) -> str:
    if lengths == _DEFAULT_LENGTHS:
        return "a five-letter word"
    ordered = sorted(lengths)
    if len(ordered) == 1:
        return f"a {ordered[0]}-letter word"
    if ordered == list(range(ordered[0], ordered[-1] + 1)):
        return f"a word of {ordered[0]}-{ordered[-1]} letters"
    return "a word of " + ", ".join(map(str, ordered)) + " letters"


def load_words(path: str | Path, *, lengths: Collection[int] | None = None) -> tuple[str, ...]:
    """Load one list, lowercased, deduplicated, and validated as lowercase ASCII words."""
    allowed = frozenset(lengths) if lengths is not None else _DEFAULT_LENGTHS
    if not allowed:
        raise ValueError("at least one word length is required")

    resolved = _resolve(path)
    key = (resolved, allowed)
    cached = _CACHE.get(key)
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
        if len(word) not in allowed or not word.isascii() or not word.isalpha():
            raise ValueError(f"{resolved}:{number}: expected {_expected(allowed)}, got {line!r}")
        if word not in seen:
            seen.add(word)
            words.append(word)

    if not words:
        raise ValueError(f"{resolved}: word list is empty")

    loaded = tuple(words)
    _CACHE[key] = loaded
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
