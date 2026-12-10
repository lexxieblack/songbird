"""Word-list loading, validation, and the packaged daily lists."""

from pathlib import Path

import pytest

from songbird.games.words import WordListNotFoundError, load_word_lists, load_words


def test_load_lowercases_deduplicates_and_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "words.txt"
    path.write_text("CRANE\n\ncrane\nslate\n")

    assert load_words(path) == ("crane", "slate")


def test_bad_line_reports_the_file_and_line_number(tmp_path: Path) -> None:
    path = tmp_path / "words.txt"
    path.write_text("crane\nfour\n")

    with pytest.raises(ValueError, match=r"words\.txt:2"):
        load_words(path)


def test_missing_file_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(WordListNotFoundError):
        load_words(tmp_path / "missing.txt")


def test_answers_are_a_subset_of_allowed_guesses() -> None:
    answers, allowed = load_word_lists("answers.txt", "allowed.txt")

    assert answers
    assert allowed
    assert set(answers) <= set(allowed)


def test_cache_returns_the_same_loaded_list() -> None:
    first = load_words("answers.txt")
    second = load_words("answers.txt")

    assert first is second
