from types import SimpleNamespace

import pytest
from PIL import Image

from songbird.models.image_translation import ImageTranslationError
from songbird.utils.ocr import (
    available_languages,
    is_cjk,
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
) -> str:
    return f"{level}\t1\t1\t1\t{line}\t{word}\t{left}\t{top}\t{width}\t{height}\t{conf}\t{text}"


def test_parse_tsv_groups_words_into_one_line() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "Hello", word=1),
            _row(55, 20, 30, 20, "world", word=2),
        ]
    )

    boxes = parse_tsv(tsv)

    assert len(boxes) == 1
    assert boxes[0].text == "Hello world"
    assert (boxes[0].left, boxes[0].top, boxes[0].right, boxes[0].bottom) == (10, 20, 85, 40)


def test_parse_tsv_splits_runs_separated_by_a_wide_gap() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "Sign", word=1),
            _row(200, 20, 30, 20, "in", word=2),
        ]
    )

    boxes = parse_tsv(tsv)

    assert [box.text for box in boxes] == ["Sign", "in"]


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

    assert [box.text for box in parse_tsv(tsv)] == ["real"]


def test_parse_tsv_orders_boxes_top_to_bottom() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 120, 40, 20, "second", line=2),
            _row(10, 20, 40, 20, "first", line=1),
        ]
    )

    assert [box.text for box in parse_tsv(tsv)] == ["first", "second"]


def test_parse_tsv_ignores_non_word_levels() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(10, 20, 40, 20, "Hello", level=4),
            _row(10, 20, 40, 20, "Hello"),
        ]
    )

    assert [box.text for box in parse_tsv(tsv)] == ["Hello"]


def test_read_text_returns_boxes_from_tesseract_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    tsv = "\n".join([HEADER, _row(10, 20, 40, 20, "Hello")])
    output = SimpleNamespace(returncode=0, stdout=tsv.encode(), stderr=b"")
    monkeypatch.setattr("songbird.utils.ocr.subprocess.run", lambda *_args, **_kwargs: output)

    boxes = read_text(Image.new("RGB", (20, 20), "white"), "eng", "tesseract")

    assert [box.text for box in boxes] == ["Hello"]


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
