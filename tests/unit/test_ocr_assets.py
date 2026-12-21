"""Regression checks against the manual OCR image fixtures in scripts/ocr_test_assets/."""

import shutil
from pathlib import Path

import pytest

from songbird.utils import image as images
from songbird.utils import ocr

_ASSETS = Path(__file__).resolve().parents[2] / "scripts" / "ocr_test_assets"
_TESSERACT = shutil.which("tesseract")
_AVAILABLE = ocr.available_languages("tesseract") if _TESSERACT else frozenset()

pytestmark = pytest.mark.skipif(
    _TESSERACT is None or not _ASSETS.is_dir() or not {"eng", "swe"} <= _AVAILABLE,
    reason="tesseract with eng and swe language packs and OCR assets are needed",
)


def _read(name: str, language: str) -> list[str]:
    path = _ASSETS / name
    if not path.is_file():
        pytest.skip(f"missing OCR asset: {name}")
    image = images.load_image(path.read_bytes(), 2000)
    return [paragraph.text for paragraph in ocr.read_text(image, language, "tesseract")]


def test_long_text_recovers_paragraphs_without_icon_noise() -> None:
    texts = _read("long_text.png", "eng")
    joined = " ".join(texts)

    assert len(texts) == 6
    assert "What to read before you walk" in joined
    assert "Nearest Cognito Pin" in joined
    assert not any(text.startswith(("e ", "¢ ")) for text in texts)


def test_short_text_recovers_labels_without_icons() -> None:
    texts = _read("short_text.png", "eng")

    assert texts == ["Silver Palace", "Home", "DATABASE", "2. Characters", "Motives", "4 Epiphanies"]


def test_short_text_over_images_recovers_all_six_labels() -> None:
    texts = _read("short_text_over_images.png", "eng")

    assert "Born With a Silver Spoon" in texts
    assert "Queen's Divine Right" in texts
    assert len(texts) == 6


def test_different_fonts_and_angles_recovers_both_panels() -> None:
    texts = _read("different_fonts_and_angles.png", "eng")
    joined = " ".join(texts)

    assert "English Manga" in joined
    assert "Translated by fans!" in joined
    assert "New. translated manga being added all the time!" in joined


def test_sparse_banner_recovers_discount_and_date_text() -> None:
    texts = _read("different_fonts_angles_and_textures.png", "eng")
    joined = " ".join(texts)

    assert "Discounts on new and popular releases!" in joined
    assert "Doujin & Smartphone Games" in joined
    assert "Winter Sale" in joined
    assert "Ends Feb 15, 2027, 1:59 PM (JST)" in joined
    assert "Up to" in joined
    assert "OFF" in joined


def test_swedish_asset_keeps_diacritics_with_the_swedish_pack() -> None:
    joined = " ".join(_read("swedish_multiple_fonts.png", "swe"))

    assert "Olika uttryck med" in joined
    assert "få-får-fick-fått" in joined
    assert "Jag får ficka på jobbet idag" in joined
    assert "Betydelse" in joined
    assert "Den enklaste betydelsen är" in joined
    assert "någon annan." in joined
    assert "månads semester!" in joined
