import math
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from songbird.models.image_translation import ImageTranslationError
from songbird.models.ocr import Box, TextLine, TextParagraph, TextWord
from songbird.utils.ocr import (
    _consensus_skew,
    _map_paragraphs_back,
    _rotate_image,
    available_languages,
    is_cjk,
    join_lines,
    join_words,
    looks_translatable,
    parse_tsv,
    read_text,
    resolve_languages,
    tesseract_language,
)

HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"


def _row(
    left: int,
    top: int,
    width: int,
    height: int,
    text: str,
    *,
    conf: int = 95,
    line: int = 1,
    word: int = 1,
    level: int = 5,
    block: int = 1,
    par: int = 1,
) -> str:
    return f"{level}\t1\t{block}\t{par}\t{line}\t{word}\t{left}\t{top}\t{width}\t{height}\t{conf}\t{text}"


def test_parse_tsv_groups_words_into_a_paragraph() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "Hello", word=1),
            _row(55, 20, 30, 20, "world", word=2),
        ]
    )

    paragraphs = parse_tsv(tsv)

    assert len(paragraphs) == 1
    assert paragraphs[0].text == "Hello world"
    line = paragraphs[0].lines[0]
    assert line.text == "Hello world"
    assert (line.box.left, line.box.top, line.box.right, line.box.bottom) == (10, 20, 85, 40)


def test_parse_tsv_splits_runs_separated_by_a_wide_gap() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "Sign", word=1),
            _row(200, 20, 30, 20, "in", word=2),
        ]
    )

    paragraphs = parse_tsv(tsv)

    assert [paragraph.text for paragraph in paragraphs] == ["Sign", "in"]


def test_parse_tsv_joins_cjk_without_spaces() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 30, 20, "アカ", word=1),
            _row(42, 20, 30, 20, "ウン", word=2),
            _row(74, 20, 30, 20, "ト", word=3),
        ]
    )

    assert parse_tsv(tsv)[0].text == "アカウント"


def test_parse_tsv_preserves_right_to_left_word_order() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(300, 20, 80, 20, "مرحبا", word=1),
            _row(200, 20, 90, 20, "بالعالم", word=2),
        ]
    )

    assert parse_tsv(tsv)[0].text == "مرحبا بالعالم"


def test_parse_tsv_keeps_text_that_starts_with_a_quote() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, '"quoted', word=1, line=1),
            _row(55, 20, 40, 20, 'text"', word=2, line=1),
            _row(10, 50, 40, 20, "real", word=1, par=2),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv)] == ['"quoted text"', "real"]


def test_parse_tsv_drops_low_confidence_and_untranslatable_rows() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "noise", conf=5),
            _row(10, 60, 40, 20, "••••", line=2),
            _row(10, 100, 90, 20, "you@example.com", line=3),
            _row(10, 140, 40, 20, "real", line=4),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv)] == ["real"]


def test_parse_tsv_drops_a_giant_low_confidence_outlier_word() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "tiny", word=1),
            _row(55, 20, 40, 20, "real", word=2),
            _row(100, 20, 60, 60, "Giant", word=3, conf=50),
        ]
    )

    paragraphs = parse_tsv(tsv)

    assert paragraphs[0].text == "tiny real"
    assert paragraphs[0].lines[0].box.height == 20


def test_parse_tsv_splits_overlapping_side_by_side_labels() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(400, 30, 75, 27, "Manga", line=1),
            _row(327, 52, 78, 28, "WY", word=1, line=2),
            _row(374, 52, 31, 28, "id", word=2, line=2),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv)] == ["Manga", "WY id"]


def test_parse_tsv_orders_lines_top_to_bottom() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 50, 40, 20, "second", line=2),
            _row(10, 20, 40, 20, "first", line=1),
        ]
    )

    paragraph = parse_tsv(tsv)[0]

    assert [line.text for line in paragraph.lines] == ["first", "second"]
    assert paragraph.text == "first second"


def test_parse_tsv_ignores_non_word_levels() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "Hello", level=4),
            _row(10, 20, 40, 20, "Hello"),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv)] == ["Hello"]


def test_parse_tsv_drops_short_lines_relative_to_the_page_height() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 7, "small"),
            _row(10, 60, 40, 9, "readable", line=2),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv, page_height=2000)] == ["readable"]


def test_parse_tsv_reads_two_columns_column_by_column() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "Left", word=1, line=1),
            _row(400, 20, 40, 20, "Right", word=2, line=1),
            _row(10, 50, 40, 20, "one", word=1, line=2),
            _row(400, 50, 40, 20, "two", word=2, line=2),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv)] == ["Left one", "Right two"]


def test_parse_tsv_keeps_a_title_above_a_narrower_footer() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(300, 20, 100, 20, "Title", line=1),
            _row(10, 100, 60, 20, "Footer", line=2),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv)] == ["Title", "Footer"]


def test_parse_tsv_joins_hyphenated_and_cjk_lines() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 60, 20, "trans-", line=1, par=1),
            _row(10, 50, 50, 20, "lated", line=2, par=1),
            _row(10, 90, 30, 20, "アカ", line=1, par=2),
            _row(10, 120, 30, 20, "ウン", line=2, par=2),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv)] == ["translated", "アカウン"]


def test_parse_tsv_splits_a_vertical_gap_in_one_paragraph() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "first", line=1),
            _row(10, 80, 40, 20, "second", line=2),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv)] == ["first", "second"]


def test_parse_tsv_caps_total_words(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("songbird.utils.ocr.MAX_WORDS", 2)
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 20, 20, "one", word=1, line=1),
            _row(40, 20, 20, 20, "two", word=2, line=1),
            _row(10, 50, 20, 20, "three", word=1, line=2),
            _row(40, 50, 20, 20, "four", word=2, line=2),
        ]
    )

    assert [paragraph.text for paragraph in parse_tsv(tsv)] == ["one two"]


def test_read_text_returns_paragraphs_from_tesseract_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    tsv = "\n".join([HEADER, _row(10, 20, 40, 20, "Hello")])
    output = SimpleNamespace(returncode=0, stdout=tsv.encode(), stderr=b"")
    calls: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> SimpleNamespace:
        calls.append(args)
        return output

    monkeypatch.setattr("songbird.utils.ocr.subprocess.run", fake_run)

    paragraphs = read_text(Image.new("RGB", (20, 20), "white"), "eng", "tesseract")

    assert [paragraph.text for paragraph in paragraphs] == ["Hello"]
    assert calls[0][:3] == ["tesseract", "stdin", "stdout"]
    assert "--psm" in calls[0] and "3" in calls[0] and "tsv" in calls[0]


def test_read_text_reports_a_missing_tesseract_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_missing(*_args: object, **_kwargs: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr("songbird.utils.ocr.subprocess.run", raise_missing)

    with pytest.raises(ImageTranslationError, match="not installed"):
        read_text(Image.new("RGB", (20, 20), "white"), "eng", "tesseract")


def test_read_text_surfaces_stderr_when_tesseract_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    failed = SimpleNamespace(returncode=1, stdout=b"", stderr=b"bad lang")
    monkeypatch.setattr("songbird.utils.ocr.subprocess.run", lambda *_args, **_kwargs: failed)

    with pytest.raises(ImageTranslationError, match="bad lang"):
        read_text(Image.new("RGB", (20, 20), "white"), "eng", "tesseract")


def test_tesseract_language_accepts_short_codes() -> None:
    assert tesseract_language("en") == "eng"
    assert tesseract_language("ko") == "kor"
    assert tesseract_language("ja") == "jpn"
    assert tesseract_language("Chinese") == "chi_sim"
    assert tesseract_language("Notalanguage") is None


def test_is_cjk_and_join_words() -> None:
    assert is_cjk("ア")
    assert is_cjk("漢")
    assert is_cjk("한")
    assert not is_cjk("A")

    assert join_words(["Hello", "world"]) == "Hello world"
    assert join_words(["アカ", "ウン", "ト"]) == "アカウント"
    assert join_words(["メール", "song"]) == "メール song"


def test_join_lines_handles_hyphens_and_cjk() -> None:
    assert join_lines(["trans-", "lated"]) == "translated"
    assert join_lines(["アカ", "ウン"]) == "アカウン"
    assert join_lines(["Hello", "world"]) == "Hello world"
    assert join_lines(["well-", "known"]) == "wellknown"


def test_looks_translatable_skips_addresses_and_symbols() -> None:
    assert looks_translatable("Hello world")
    assert looks_translatable("保存")
    assert not looks_translatable("••••••")
    assert not looks_translatable("you@example.com")
    assert not looks_translatable("you @example.com")
    assert not looks_translatable("https://example.com")
    assert not looks_translatable("www.example.com")


def test_resolve_languages_prefers_the_requested_pack(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("songbird.utils.ocr.available_languages", lambda _binary: frozenset({"eng", "swe"}))

    assert resolve_languages("eng+jpn", "swedish", "tesseract") == "swe"


def test_resolve_languages_raises_for_a_missing_pack(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("songbird.utils.ocr.available_languages", lambda _binary: frozenset({"eng"}))

    with pytest.raises(ImageTranslationError, match="Installed packs: eng"):
        resolve_languages("eng", "swedish", "tesseract")


def test_resolve_languages_rejects_an_unknown_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("songbird.utils.ocr.available_languages", lambda _binary: frozenset({"eng"}))

    with pytest.raises(ImageTranslationError, match="recognise"):
        resolve_languages("eng", "notalanguage", "tesseract")


def test_resolve_languages_filters_the_configured_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("songbird.utils.ocr.available_languages", lambda _binary: frozenset({"eng", "swe", "jpn"}))

    assert resolve_languages("eng+swe+chi_sim", "auto", "tesseract") == "eng+swe"


def test_resolve_languages_falls_back_when_no_configured_pack_is_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("songbird.utils.ocr.available_languages", lambda _binary: frozenset({"eng"}))
    assert resolve_languages("deu", "auto", "tesseract") == "eng"

    monkeypatch.setattr("songbird.utils.ocr.available_languages", lambda _binary: frozenset({"jpn"}))
    assert resolve_languages("deu", "auto", "tesseract") == "jpn"

    monkeypatch.setattr("songbird.utils.ocr.available_languages", lambda _binary: frozenset())
    assert resolve_languages("deu", "auto", "tesseract") == "deu"


def test_available_languages_returns_empty_when_the_binary_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_missing(*_args: object, **_kwargs: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr("songbird.utils.ocr.subprocess.run", raise_missing)

    assert available_languages("tesseract") == frozenset()


def test_available_languages_ignores_the_report_header(monkeypatch: pytest.MonkeyPatch) -> None:
    output = SimpleNamespace(
        stdout="List of available languages in /usr/share/tessdata (2):\neng\nswe\n",
        stderr="",
    )
    monkeypatch.setattr("songbird.utils.ocr.subprocess.run", lambda *_args, **_kwargs: output)

    assert available_languages("tesseract") == frozenset({"eng", "swe"})


def test_deskew_transform_round_trips_a_line_box() -> None:
    image = Image.new("RGB", (200, 100), "white")
    angle = math.radians(5)
    _, matrix = _rotate_image(image, angle)
    original = np.array([80.0, 50.0])
    rotated_point = matrix[:, :2] @ original + matrix[:, 2]
    center_x, center_y = float(rotated_point[0]), float(rotated_point[1])
    box = Box(left=center_x - 20, top=center_y - 8, right=center_x + 20, bottom=center_y + 8)
    word = TextWord(text="Hello", box=box)
    line = TextLine(words=[word], box=box, text="Hello")
    paragraph = TextParagraph(lines=[line], box=box, text="Hello")

    _map_paragraphs_back([paragraph], matrix, angle)

    assert line.box.center == pytest.approx((80.0, 50.0), abs=0.5)
    assert line.box.width == pytest.approx(40.0)
    assert line.box.height == pytest.approx(16.0)
    assert line.box.angle == pytest.approx(angle)
    assert word.box.angle == pytest.approx(angle)
    assert paragraph.box.left <= line.box.left


def test_consensus_skew_detects_a_uniform_tilt() -> None:
    def tilted_page(first_slope: float, second_slope: float) -> tuple[Image.Image, list[TextParagraph]]:
        image = Image.new("RGB", (400, 220), "white")
        draw = ImageDraw.Draw(image)
        paragraphs: list[TextParagraph] = []
        for base, slope in ((30, first_slope), (130, second_slope)):
            for index in range(6):
                left = 20 + index * 50
                top = int(base + index * slope)
                draw.rectangle((left, top, left + 5, top + 20), fill=(0, 0, 0))
            box = Box(
                left=18,
                top=int(min(base, base + 5 * slope)) - 2,
                right=20 + 5 * 50 + 6,
                bottom=int(max(base, base + 5 * slope)) + 22,
            )
            paragraphs.append(TextParagraph(lines=[TextLine(box=box, text="Hello")], box=box, text="Hello"))
        return image, paragraphs

    angle = _consensus_skew(*tilted_page(4.0, 4.0))
    assert angle is not None
    assert angle == pytest.approx(math.atan2(4.0, 50.0), abs=math.radians(1.0))

    assert _consensus_skew(*tilted_page(4.0, -4.0)) is None


def test_read_text_uses_deskewed_paragraphs_when_they_are_better(monkeypatch: pytest.MonkeyPatch) -> None:
    first_tsv = "\n".join([HEADER, _row(10, 20, 40, 20, "rough", conf=60)])
    second_tsv = "\n".join([HEADER, _row(10, 20, 40, 20, "better", conf=95)])
    calls: list[str] = []

    def fake_run(_image: Image.Image, _language_set: str, _binary: str, *, psm: str) -> str:
        calls.append(psm)
        if len(calls) == 1:
            return first_tsv
        if len(calls) == 4:
            return second_tsv
        return HEADER

    def fake_rotate(image: Image.Image, _angle: float) -> tuple[Image.Image, np.ndarray]:
        return image, np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])

    monkeypatch.setattr("songbird.utils.ocr._run_tesseract", fake_run)
    monkeypatch.setattr("songbird.utils.ocr._consensus_skew", lambda _image, _paragraphs: math.radians(5))
    monkeypatch.setattr("songbird.utils.ocr._rotate_image", fake_rotate)

    paragraphs = read_text(Image.new("RGB", (100, 60), "white"), "eng", "tesseract")

    assert calls == ["3", "11", "3", "3", "11", "3"]
    assert [paragraph.text for paragraph in paragraphs] == ["better"]


def test_read_text_merges_adjacent_sparse_fragments(monkeypatch: pytest.MonkeyPatch) -> None:
    dense = HEADER
    sparse_rows = [
        _row(100, 40, 90, 27, "Queen's", line=1),
        _row(199, 40, 41, 27, "Right", line=2),
        _row(300, 40, 20, 20, "x", line=3),
    ]
    sparse = "\n".join([HEADER, *sparse_rows])

    def fake_run(_image: Image.Image, _language_set: str, _binary: str, *, psm: str) -> str:
        return dense if psm == "3" else sparse

    monkeypatch.setattr("songbird.utils.ocr._run_tesseract", fake_run)

    paragraphs = read_text(Image.new("RGB", (400, 100), "white"), "eng", "tesseract")

    assert [paragraph.text for paragraph in paragraphs] == ["Queen's Right"]


def test_read_text_uses_a_longer_sparse_line_over_a_truncated_dense_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dense = "\n".join([HEADER, _row(100, 20, 100, 30, "Feb 15, 2027", conf=90)])
    sparse = "\n".join([HEADER, _row(50, 20, 150, 30, "Ends Feb 15, 2027", conf=95)])

    def fake_run(_image: Image.Image, _language_set: str, _binary: str, *, psm: str) -> str:
        return dense if psm == "3" else sparse

    monkeypatch.setattr("songbird.utils.ocr._run_tesseract", fake_run)

    paragraphs = read_text(Image.new("RGB", (300, 100), "white"), "eng", "tesseract")

    assert [paragraph.text for paragraph in paragraphs] == ["Ends Feb 15, 2027"]
    assert paragraphs[0].lines[0].box.left == 50


def test_parse_tsv_trims_an_inflated_word_box() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(71, 260, 60, 21, "Born", word=1),
            _row(135, 239, 65, 52, "With", word=2),
            _row(209, 264, 15, 17, "a", word=3),
            _row(231, 245, 75, 36, "Silver", word=4),
        ]
    )

    box = parse_tsv(tsv)[0].lines[0].box

    assert box.top == pytest.approx(252.5)
    assert box.bottom == pytest.approx(281.0)
    assert box.height == pytest.approx(28.5)
    line = parse_tsv(tsv)[0].lines[0]
    assert line.erase_box is not None
    assert line.erase_box.top == pytest.approx(252.5 - 8.55)
    assert line.erase_box.bottom == pytest.approx(281.0 + 8.55)


def test_parse_tsv_drops_edge_icon_tokens_but_keeps_numbers() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(56, 327, 35, 30, "f", word=1, line=1, conf=71),
            _row(113, 331, 82, 24, "Home", word=2, line=1, conf=97),
            _row(57, 697, 33, 32, "4", word=1, line=2, conf=78),
            _row(113, 700, 154, 31, "Epiphanies", word=2, line=2, conf=95),
            _row(10, 430, 30, 28, "¥", word=1, line=3, par=2, conf=55),
            _row(50, 430, 80, 25, "Motives", word=2, line=3, par=2, conf=97),
        ]
    )

    paragraphs = parse_tsv(tsv)

    assert [paragraph.text for paragraph in paragraphs] == ["Home", "4 Epiphanies", "Motives"]
    assert paragraphs[0].lines[0].box.left == 113
    assert paragraphs[2].lines[0].box.left == 50


def test_consensus_skew_ignores_a_minority_outlier(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("RGB", (100, 100), "white")
    paragraphs: list[TextParagraph] = []
    for index in range(3):
        box = Box(left=10, top=10 + index * 20, right=90, bottom=25 + index * 20)
        paragraphs.append(TextParagraph(lines=[TextLine(box=box)], box=box))
    values = iter([math.radians(5), math.radians(5), math.radians(-5)])
    monkeypatch.setattr("songbird.utils.ocr.text_style.measure_line_angle", lambda _image, _box: next(values))

    angle = _consensus_skew(image, paragraphs)

    assert angle == pytest.approx(math.radians(5))


def test_read_text_does_not_duplicate_a_repeated_sparse_line(monkeypatch: pytest.MonkeyPatch) -> None:
    dense = "\n".join([HEADER, _row(100, 40, 200, 27, "Queen's Divine Right", conf=95)])
    sparse = "\n".join([HEADER, _row(100, 40, 200, 27, "Queen's Divine Right Queen's Divine Right", conf=96)])

    def fake_run(_image: Image.Image, _language_set: str, _binary: str, *, psm: str) -> str:
        return dense if psm == "3" else sparse

    monkeypatch.setattr("songbird.utils.ocr._run_tesseract", fake_run)

    paragraphs = read_text(Image.new("RGB", (400, 100), "white"), "eng", "tesseract")

    assert [paragraph.text for paragraph in paragraphs] == ["Queen's Divine Right"]


def test_read_text_keeps_column_order_when_sparse_extras_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    dense = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "Left", word=1, line=1),
            _row(400, 20, 40, 20, "Right", word=2, line=1),
            _row(10, 50, 40, 20, "one", word=1, line=2),
            _row(400, 50, 40, 20, "two", word=2, line=2),
        ]
    )
    sparse = "\n".join([HEADER, _row(10, 80, 40, 20, "Footer", line=3)])

    def fake_run(_image: Image.Image, _language_set: str, _binary: str, *, psm: str) -> str:
        return dense if psm == "3" else sparse

    monkeypatch.setattr("songbird.utils.ocr._run_tesseract", fake_run)

    paragraphs = read_text(Image.new("RGB", (500, 120), "white"), "eng", "tesseract")

    assert [paragraph.text for paragraph in paragraphs] == ["Left one", "Footer", "Right two"]
