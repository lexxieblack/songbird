import math

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from songbird.models.ocr import Box, TextLine, TextStyle
from songbird.utils import text_style
from songbird.utils.fonts import Face, pick_font


def _face(language: str = "en", *, bold: bool = False, italic: bool = False) -> Face:
    face = pick_font(language, bold=bold, italic=italic)
    if face is None:
        pytest.skip("no usable font on this host")
    return face


def _font(face: Face, size: int = 40) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(face[0], size, index=face[1])


def _draw_text(
    image: Image.Image,
    text: str,
    *,
    face: Face,
    fill: str | tuple[int, int, int],
    xy: tuple[int, int] = (20, 30),
) -> Box:
    draw = ImageDraw.Draw(image)
    font = _font(face)
    draw.text(xy, text, font=font, fill=fill)
    left, top, right, bottom = draw.textbbox(xy, text, font=font)
    return Box(left=left, top=top, right=right, bottom=bottom)


def _style(image: Image.Image, box: Box) -> tuple[TextStyle, TextLine]:
    line = TextLine(box=box)
    style = text_style.analyze_line(image, line)
    return style, line


def test_flat_light_text_style() -> None:
    face = _face()
    image = Image.new("RGB", (520, 130), "white")
    box = _draw_text(image, "Hello world", face=face, fill=(0, 0, 0))

    style, line = _style(image, box)

    assert style.background_kind == "flat"
    assert all(channel >= 250 for channel in style.background_color)
    assert all(channel <= 25 for channel in style.text_color)
    assert not style.bold
    assert not style.italic
    assert style.stroke_width == 0.0
    assert not style.shadow
    assert style.font_size > 0
    assert style.reliable
    assert line.box.angle == pytest.approx(0.0, abs=math.radians(0.5))


def test_flat_dark_text_style() -> None:
    face = _face()
    image = Image.new("RGB", (520, 130), (20, 30, 40))
    box = _draw_text(image, "Hello world", face=face, fill=(245, 245, 245))

    style, _ = _style(image, box)

    assert style.background_kind == "flat"
    assert style.background_color == pytest.approx((20, 30, 40), abs=4)
    assert all(channel >= 230 for channel in style.text_color)


def test_bold_estimation_from_bar_thickness() -> None:
    def bars(bar_width: int) -> tuple[Image.Image, Box]:
        image = Image.new("RGB", (400, 100), "white")
        draw = ImageDraw.Draw(image)
        gap, height, top, base = 12, 40, 20, 20
        for index in range(4):
            left = base + index * (bar_width + gap)
            draw.rectangle((left, top, left + bar_width - 1, top + height - 1), fill=(0, 0, 0))
        box = Box(left=base, top=top, right=base + 3 * (bar_width + gap) + bar_width, bottom=top + height)
        return image, box

    thin_image, thin_box = bars(2)
    thick_image, thick_box = bars(8)

    assert not _style(thin_image, thin_box)[0].bold
    assert _style(thick_image, thick_box)[0].bold


def test_italic_estimation_from_slanted_bars() -> None:
    def bars(slant: int) -> tuple[Image.Image, Box]:
        image = Image.new("RGB", (400, 100), "white")
        draw = ImageDraw.Draw(image)
        width, gap, height, top, base = 4, 8, 30, 25, 20
        for index in range(12):
            left = base + index * (width + gap)
            draw.polygon(
                [
                    (left + slant, top),
                    (left + slant + width, top),
                    (left + width, top + height),
                    (left, top + height),
                ],
                fill=(0, 0, 0),
            )
        box = Box(left=base, top=top, right=base + 11 * (width + gap) + width + slant, bottom=top + height)
        return image, box

    straight_image, straight_box = bars(0)
    slanted_image, slanted_box = bars(6)

    assert not _style(straight_image, straight_box)[0].italic
    assert _style(slanted_image, slanted_box)[0].italic


def test_vertical_gradient_background_style() -> None:
    face = _face()
    pixels = np.zeros((160, 500, 3), dtype=np.uint8)
    for row in range(160):
        value = int(10 + (120 - 10) * row / 159)
        pixels[row, :, :] = value
    image = Image.fromarray(pixels)
    box = _draw_text(image, "Hello world", face=face, fill=(255, 255, 255))

    style, _ = _style(image, box)

    assert style.background_kind == "gradient"
    assert style.gradient_direction == "vertical"
    assert sum(style.background_end) > sum(style.background_start) + 30
    assert all(channel >= 230 for channel in style.text_color)


def test_horizontal_gradient_background_style() -> None:
    face = _face()
    pixels = np.zeros((160, 500, 3), dtype=np.uint8)
    for column in range(500):
        value = int(20 + (160 - 20) * column / 499)
        pixels[:, column, :] = value
    image = Image.fromarray(pixels)
    box = _draw_text(image, "Hello world", face=face, fill=(255, 255, 255))

    style, _ = _style(image, box)

    assert style.background_kind == "gradient"
    assert style.gradient_direction == "horizontal"
    assert sum(style.background_end) > sum(style.background_start) + 20


def test_textured_background_style() -> None:
    face = _face()
    rng = np.random.default_rng(0)
    pixels = np.clip(200 + rng.normal(0, 30, (160, 500, 3)), 0, 255).astype(np.uint8)
    image = Image.fromarray(pixels)
    box = _draw_text(image, "Hello world", face=face, fill=(0, 0, 0))

    style, _ = _style(image, box)

    assert style.background_kind == "textured"
    assert style.gradient_direction is None


def test_stroke_detection() -> None:
    face = _face()
    image = Image.new("RGB", (420, 130), "white")
    draw = ImageDraw.Draw(image)
    font = _font(face)
    draw.text((20, 30), "Hello world", font=font, fill=(0, 0, 0), stroke_width=2, stroke_fill=(200, 30, 30))
    left, top, right, bottom = draw.textbbox((20, 30), "Hello world", font=font, stroke_width=2)
    style, _ = _style(image, Box(left=left, top=top, right=right, bottom=bottom))

    assert style.stroke_width > 0
    assert style.stroke_color is not None
    assert style.stroke_color[0] > style.stroke_color[1] + 100
    assert not style.shadow


def test_shadow_detection() -> None:
    face = _face()
    image = Image.new("RGB", (420, 130), "white")
    draw = ImageDraw.Draw(image)
    font = _font(face)
    draw.text((23, 33), "Hello world", font=font, fill=(40, 40, 140))
    draw.text((20, 30), "Hello world", font=font, fill=(0, 0, 0))
    left, top, right, bottom = draw.textbbox((20, 30), "Hello world", font=font)
    style, _ = _style(image, Box(left=left, top=top, right=right, bottom=bottom))

    assert style.shadow
    assert style.shadow_color is not None
    assert style.shadow_color[2] > style.shadow_color[0] + 50
    assert style.stroke_width == 0.0


def test_rotation_detection() -> None:

    face = _face()
    layer = Image.new("RGBA", (400, 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.text((30, 40), "Hello world", font=_font(face, 36), fill=(0, 0, 0, 255))
    rotated = layer.rotate(-6, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(0, 0, 0, 0))
    bounds = rotated.getbbox()
    assert bounds is not None
    image = Image.new("RGB", rotated.size, "white")
    image.paste(rotated, (0, 0), rotated)
    box = Box(left=bounds[0], top=bounds[1], right=bounds[2], bottom=bounds[3])

    _, line = _style(image, box)

    assert line.box.angle == pytest.approx(math.radians(6), abs=math.radians(1.5))


def test_blank_line_has_safe_defaults() -> None:
    style, _ = _style(Image.new("RGB", (100, 60), "white"), Box(left=10, top=10, right=90, bottom=40))

    assert style.background_kind == "flat"
    assert style.background_color == (255, 255, 255)
    assert style.text_color == (17, 17, 17)
    assert style.stroke_width == 0.0
    assert not style.shadow


def test_unreliable_mask_is_flagged() -> None:
    image = Image.new("RGB", (200, 100), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, 159, 59), fill=(210, 50, 90))

    style, _ = _style(image, Box(left=20, top=20, right=160, bottom=60))

    assert not style.reliable
