"""Daily transmission rules: answer selection and duplicate-letter scoring."""

from datetime import date, timedelta

import pytest

from songbird.games.daily import Letter, score, select_answer

ANSWERS = ("crane", "slate", "audio", "raise", "adieu")


def test_all_green() -> None:
    assert score("crane", "crane") == [Letter.GREEN] * 5


def test_yellows_and_a_single_green() -> None:
    assert score("nacre", "crane") == [
        Letter.YELLOW,
        Letter.YELLOW,
        Letter.YELLOW,
        Letter.YELLOW,
        Letter.GREEN,
    ]


def test_grey_letters() -> None:
    assert score("mimic", "crane") == [
        Letter.GREY,
        Letter.GREY,
        Letter.GREY,
        Letter.GREY,
        Letter.YELLOW,
    ]


def test_duplicate_letters_follow_the_two_pass_rule() -> None:
    assert score("babes", "abbey") == [
        Letter.YELLOW,
        Letter.YELLOW,
        Letter.GREEN,
        Letter.GREEN,
        Letter.GREY,
    ]


def test_green_consumes_one_duplicate_before_yellow() -> None:
    assert score("abbes", "abbey") == [
        Letter.GREEN,
        Letter.GREEN,
        Letter.GREEN,
        Letter.GREEN,
        Letter.GREY,
    ]


def test_three_of_a_kind_only_marks_what_remains() -> None:
    assert score("bobby", "abbey") == [
        Letter.YELLOW,
        Letter.GREY,
        Letter.GREEN,
        Letter.GREY,
        Letter.GREEN,
    ]


def test_scoring_rejects_bad_lengths() -> None:
    with pytest.raises(ValueError):
        score("four", "crane")
    with pytest.raises(ValueError):
        score("crane", "four")


def test_answer_is_stable_and_in_the_list() -> None:
    day = date(2026, 12, 9)

    first = select_answer(day, ANSWERS)
    second = select_answer(day, ANSWERS)

    assert first == second
    assert first in ANSWERS


def test_answer_does_not_depend_on_input_order() -> None:
    day = date(2026, 12, 9)

    assert select_answer(day, ANSWERS) == select_answer(day, tuple(reversed(ANSWERS)))


def test_selection_varies_across_days() -> None:
    start = date(2026, 1, 1)
    picks = {select_answer(start + timedelta(days=offset), ANSWERS) for offset in range(30)}

    assert len(picks) > 1


def test_empty_answer_list_is_rejected() -> None:
    with pytest.raises(ValueError):
        select_answer(date(2026, 12, 9), ())
