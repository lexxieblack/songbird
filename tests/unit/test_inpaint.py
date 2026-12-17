import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from songbird.models.ocr import Box, TextLine
from songbird.utils import text_style
from songbird.utils.fonts import Face, pick_font
from songbird.utils.inpaint import erase


def _face(language: str = "en") -> Face:
    face = pick_font(language)
    if face is None:
        pytest.skip("no usable font on this host")
    return face


def _draw_line(image: Image.Image, face: Face, fill: str | tuple[int, int, int]) -> TextLine:
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(face[0], 40, index=face[1])
    draw.text((20, 30), "Hello world", font=font, fill=fill)
    left, top, right, bottom = draw.textbbox((20, 30), "Hello world", font=font)
    return TextLine(box=Box(left=left, top=top, right=right, bottom=bottom), text="Hello world")


def _region(image: Image.Image, line: TextLine) -> np.ndarray:
    left, top, right, bottom = line.box.aabb()
    crop = image.convert("RGB").crop((int(left), int(top), int(right), int(bottom)))
    return np.asarray(crop, dtype=np.float32)


def test_erase_restores_a_flat_background() -> None:
    face = _face()
    clean = Image.new("RGB", (420, 120), "white")
    working = clean.copy()
    line = _draw_line(working, face, "black")
    text_style.analyze_line(working, line)

    erased = erase(working, [line])

    error = float(np.mean(np.abs(_region(erased, line) - _region(clean, line))))
    assert error < 1.0
    assert text_style.sample_glyphs(erased.convert("RGB"), line.box).ink.sum() == 0
    assert erased.convert("RGB").getpixel((400, 10)) == (255, 255, 255)


def test_erase_restores_a_gradient_background() -> None:
    face = _face()
    pixels = np.zeros((120, 420, 3), dtype=np.uint8)
    for row in range(120):
        value = int(30 + (200 - 30) * row / 119)
        pixels[row, :, :] = value
    clean = Image.fromarray(pixels)
    working = clean.copy()
    line = _draw_line(working, face, (255, 255, 255))
    style = text_style.analyze_line(working, line)
    assert style.background_kind == "gradient"

    erased = erase(working, [line])

    error = float(np.mean(np.abs(_region(erased, line) - _region(clean, line))))
    assert error < 1.0


def test_erase_reduces_text_on_a_textured_background() -> None:
    face = _face()
    rng = np.random.default_rng(0)
    pixels = np.clip(160 + rng.normal(25, 20, (120, 420, 3)), 0, 255).astype(np.uint8)
    clean = Image.fromarray(pixels)
    working = clean.copy()
    line = _draw_line(working, face, (0, 0, 0))
    style = text_style.analyze_line(working, line)
    assert style.background_kind == "textured"

    before = float(np.mean(np.abs(_region(working, line) - _region(clean, line))))
    erased = erase(working, [line])
    after = float(np.mean(np.abs(_region(erased, line) - _region(clean, line))))

    assert after < before * 0.5
