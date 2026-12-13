from datetime import timedelta
from io import BytesIO
from typing import cast

import pytest
from discord import File

from songbird.utils.text import (
    escape_markdown,
    format_code_block,
    get_codeblock_language,
    humanize_timedelta,
    is_codeblock,
    link,
    split_message,
    split_paragraph_to_sentences,
    split_text_to_paragraphs,
    strip_attachment_fences,
    strip_code_fence,
    truncate_text,
)


@pytest.mark.parametrize(
    ("text", "max_length", "suffix", "expected"),
    [
        ("", 5, "...", ""),
        ("abc", 3, "...", "abc"),
        ("abcdef", 6, "...", "abcdef"),
        ("abcdefg", 6, "...", "abc..."),
        ("abcdefg", 3, "...", "..."),
        ("abcdef", 4, "…", "abc…"),
    ],
)
def test_truncate_text(text: str, max_length: int, suffix: str, expected: str) -> None:
    assert truncate_text(text, max_length, suffix) == expected


def test_truncate_text_rejects_max_shorter_than_suffix() -> None:
    with pytest.raises(ValueError, match=r"max_length \(2\) must be at least"):
        truncate_text("abc", 2)


def test_truncate_text_short_circuits_empty_before_validating_suffix() -> None:
    assert truncate_text("", 0) == ""


@pytest.mark.parametrize(
    ("code", "language", "expected"),
    [
        ("", "", "```\n\n```"),
        ("", "python", "```python\n\n```"),
        ("print(1)", "", "```\nprint(1)\n```"),
        ("print(1)", "python", "```python\nprint(1)\n```"),
    ],
)
def test_format_code_block(code: str, language: str, expected: str) -> None:
    assert format_code_block(code, language) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ""),
        ("plain text", "plain text"),
        ("*bold*", r"\*bold\*"),
        ("_italic_", r"\_italic\_"),
        ("~~strike~~", r"\~\~strike\~\~"),
        ("`code`", r"\`code\`"),
        ("a|b", r"a\|b"),
        ("> quote", r"\> quote"),
        ("# heading", r"\# heading"),
    ],
)
def test_escape_markdown(text: str, expected: str) -> None:
    assert escape_markdown(text) == expected


def test_link() -> None:
    assert link("Songbird", "https://example.com") == "[Songbird](https://example.com)"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("```", True),
        ("```python\nx = 1\n```", True),
        ("```python\nx = 1", False),
        ("before ```\nafter", False),
        ("", False),
    ],
)
def test_is_codeblock(text: str, expected: bool) -> None:
    assert is_codeblock(text) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("```python\nx = 1\n```", "python"),
        ("```py\nx = 1\n```", "py"),
        ("```\nx = 1\n```", ""),
        ("```", ""),
        ("not a codeblock", ""),
    ],
)
def test_get_codeblock_language(text: str, expected: str) -> None:
    assert get_codeblock_language(text) == expected


def test_split_paragraph_to_sentences_keeps_punctuation_attached() -> None:
    chunks = split_paragraph_to_sentences("First sentence. Second sentence!", max_length=200)

    assert chunks == ["First sentence. Second sentence!"]


def test_split_paragraph_to_sentences_packs_sentences_up_to_the_limit() -> None:
    chunks = split_paragraph_to_sentences("First sentence. Second sentence! Third one?", max_length=33)

    assert chunks == ["First sentence. Second sentence!", "Third one?"]


def test_split_text_to_paragraphs_returns_empty_list_for_empty_text() -> None:
    assert split_text_to_paragraphs("") == []


def test_split_text_to_paragraphs_keeps_short_paragraphs_together() -> None:
    assert split_text_to_paragraphs("one\n\ntwo\n\nthree", max_length=50) == ["one\n\ntwo\n\nthree"]


def test_split_text_to_paragraphs_splits_when_over_the_limit() -> None:
    assert split_text_to_paragraphs("one\n\ntwo", max_length=5) == ["one", "two"]


def test_split_text_to_paragraphs_never_exceeds_the_limit() -> None:
    # Regression: the joining "\n\n" was not counted, producing a 2001-char chunk.
    chunks = split_text_to_paragraphs("x" * 1999 + " y z", 2000)

    assert all(len(chunk) <= 2000 for chunk in chunks)


def test_split_text_to_paragraphs_flushes_a_short_paragraph_before_a_long_one() -> None:
    chunks = split_text_to_paragraphs("short\n\n" + "a" * 250, max_length=100)

    assert chunks[0] == "short"
    assert all(len(chunk) <= 100 for chunk in chunks)


def test_split_message_empty_text() -> None:
    assert split_message("") == []


def test_split_message_whitespace_only_text() -> None:
    assert split_message("   \n\n ") == []


def test_split_message_never_exceeds_the_limit_for_unbroken_text() -> None:
    # Regression: a single 2500-char token produced a 1-char whitespace chunk and a 2502-char chunk.
    chunks = split_message("a" * 2500)

    assert all(isinstance(chunk, str) for chunk in chunks)
    strs = [chunk for chunk in chunks if isinstance(chunk, str)]
    assert all(len(chunk) <= 2000 and chunk.strip() for chunk in strs)
    assert "".join(strs) == "a" * 2500


def test_split_message_packs_paragraphs_instead_of_one_message_each() -> None:
    chunks = split_message("a" * 900 + "\n\n" + "b" * 900)

    assert len(chunks) == 1


def test_split_message_keeps_short_plain_text_whole() -> None:
    assert split_message("hello world") == ["hello world"]


def test_split_message_keeps_paragraphs_that_fit() -> None:
    assert split_message("one\n\ntwo\n\nthree") == ["one\n\ntwo\n\nthree"]


def test_split_message_keeps_small_codeblock_once() -> None:
    assert split_message("```python\nx = 1\n```") == ["```python\nx = 1\n```"]


@pytest.mark.parametrize(
    ("language", "expected_filename"),
    [("", "codeblock.txt"), ("python", "codeblock.py")],
)
def test_split_message_attaches_large_codeblocks_as_files(language: str, expected_filename: str) -> None:
    code = "\n".join("x = 1" for _ in range(10))

    chunks = split_message(f"```{language}\n{code}\n```")

    assert [chunk.filename for chunk in chunks if isinstance(chunk, File)] == [expected_filename]


def test_split_message_sanitises_unknown_codeblock_language() -> None:
    code = "\n".join("x = 1" for _ in range(10))

    chunks = split_message(f"```../etc\n{code}\n```")

    assert [chunk.filename for chunk in chunks if isinstance(chunk, File)] == ["codeblock.txt"]


def test_split_message_file_content_excludes_the_fence() -> None:
    code = "\n".join("x = 1" for _ in range(10))

    chunks = split_message(f"```python\n{code}\n```")

    file = cast(File, chunks[0])
    assert cast(BytesIO, file.fp).getvalue().decode("utf-8") == code


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("```\nx = 1\n```", "x = 1"),
        ("```python\nx = 1\n```", "x = 1"),
        ("  ```python\nx = 1\n```\n", "x = 1"),
        ("```\nx = 1\n```\ntrailing", "```\nx = 1\n```\ntrailing"),
        ("no fence", "no fence"),
        ("```inline```", "```inline```"),
    ],
)
def test_strip_code_fence(text: str, expected: str) -> None:
    assert strip_code_fence(text) == expected


def test_split_message_keeps_small_codeblocks_out_of_the_prose_chunks() -> None:
    chunks = split_message("before\n\n```python\nx = 1\n```\n\nafter")

    assert chunks == ["before", "```python\nx = 1\n```", "after"]


@pytest.mark.parametrize(
    ("delta", "expected"),
    [
        (timedelta(0), "just now"),
        (timedelta(seconds=1), "1 second"),
        (timedelta(seconds=59, microseconds=900_000), "59 seconds"),
        (timedelta(minutes=1), "1 minute"),
        (timedelta(seconds=61), "1 minute"),
        (timedelta(hours=1, minutes=2, seconds=3), "1 hour, 2 minutes"),
        (timedelta(days=1), "1 day"),
        (timedelta(days=31), "1 month, 1 day"),
        (timedelta(days=365), "1 year"),
        (timedelta(days=400), "1 year, 1 month, 5 days"),
        (timedelta(days=730), "2 years"),
        (timedelta(days=-1), "-1 day"),
        (timedelta(days=-2, seconds=86_395), "-1 day"),
    ],
)
def test_humanize_timedelta(delta: timedelta, expected: str) -> None:
    assert humanize_timedelta(delta) == expected


def test_strip_attachment_fences_drops_an_identical_block() -> None:
    text = "Here you go.\n\n```python\nprint('hi')\n```"

    assert strip_attachment_fences(text, ["print('hi')"]).strip() == "Here you go."


def test_strip_attachment_fences_keeps_a_different_block() -> None:
    text = "```python\nprint('bye')\n```"

    assert strip_attachment_fences(text, ["print('hi')"]) == text


def test_strip_attachment_fences_without_attachments_is_a_no_op() -> None:
    text = "```python\nprint('hi')\n```"

    assert strip_attachment_fences(text, []) == text


def test_strip_attachment_fences_ignores_inline_code() -> None:
    text = "Run ```install.sh``` first."

    assert strip_attachment_fences(text, ["install.sh"]) == text


def test_strip_attachment_fences_removes_only_the_matching_block() -> None:
    text = "```\nkeep\n```\n\n```\nremove\n```"

    assert strip_attachment_fences(text, ["remove"]).strip() == "```\nkeep\n```"
