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


def test_lengths_accept_a_custom_range(tmp_path: Path) -> None:
    path = tmp_path / "words.txt"
    path.write_text("planet\ngalaxy\nabandoned\n")

    assert load_words(path, lengths=range(6, 11)) == ("planet", "galaxy", "abandoned")


def test_custom_lengths_reject_words_outside_the_range(tmp_path: Path) -> None:
    path = tmp_path / "words.txt"
    path.write_text("crane\n")

    with pytest.raises(ValueError, match="6-10 letters"):
        load_words(path, lengths=range(6, 11))


def test_the_cache_is_keyed_by_length(tmp_path: Path) -> None:
    path = tmp_path / "words.txt"
    path.write_text("planet\n")

    six_letters = load_words(path, lengths={6})
    assert six_letters == ("planet",)
    with pytest.raises(ValueError):
        load_words(path, lengths={5})
    assert load_words(path, lengths={6}) is six_letters
