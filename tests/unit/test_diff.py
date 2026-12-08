"""Edited-message diff formatting."""

from songbird.utils.diff import INLINE_LIMIT, build_diff


def test_identical_text_has_no_diff() -> None:
    result = build_diff("same", "same")

    assert result.inline == ""
    assert result.full == ""


def test_small_multiline_edit_uses_unified_diff_without_hunk_headers() -> None:
    result = build_diff("one\ntwo\nthree", "one\nTWO\nthree")

    assert "@@" not in result.inline
    assert "-two" in result.inline
    assert "+TWO" in result.inline
    assert "@@" in result.full


def test_later_hunks_are_separated_by_a_dash_line() -> None:
    before = "\n".join(["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"])
    after = "\n".join(["A", "b", "c", "d", "e", "f", "g", "h", "i", "J"])

    result = build_diff(before, after)

    assert "@@" not in result.inline
    assert "---" in result.inline


def test_long_single_line_typo_uses_a_compact_snippet() -> None:
    before = "a" * 1000 + "typo" + "b" * 1000
    after = "a" * 1000 + "fixed" + "b" * 1000

    result = build_diff(before, after)

    assert len(result.inline) < len(result.full)
    assert len(result.inline) < INLINE_LIMIT
    assert "typo" in result.inline
    assert "fixed" in result.inline
    assert before not in result.inline


def test_append_at_the_end_shows_the_added_text() -> None:
    result = build_diff("hello", "hello world")

    assert "+hello world" in result.inline or "+ world" in result.inline


def test_trailing_newline_change_is_still_a_diff() -> None:
    result = build_diff("hello", "hello\n")

    assert result.inline
    assert result.full


def test_full_rewrite_still_produces_a_file_payload() -> None:
    result = build_diff("before", "after")

    assert "before" in result.full
    assert "after" in result.full


def test_more_than_three_change_regions_reports_the_remainder() -> None:
    gap = "z" * 900

    result = build_diff(
        "A" + gap + "B" + gap + "C" + gap + "D" + gap + "E",
        "1" + gap + "2" + gap + "3" + gap + "4" + gap + "5",
    )

    assert "2 more change(s)" in result.inline
