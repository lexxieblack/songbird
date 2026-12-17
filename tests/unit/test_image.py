import math
from io import BytesIO

import numpy as np
import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from songbird.models.image_translation import ImageTranslationError
from songbird.models.ocr import Box, TextLine, TextParagraph
from songbird.utils.fonts import Face, pick_font
from songbird.utils.image import load_image, render


def _png(size: tuple[int, int] = (200, 100), color: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _paragraph(text: str, translated: str, box: Box) -> TextParagraph:
    return TextParagraph(lines=[TextLine(box=box, text=text)], box=box, text=text, translated=translated)


@pytest.fixture
def _latin_font(monkeypatch: pytest.MonkeyPatch) -> Face:
    chosen = pick_font("en")
    if chosen is None:
        pytest.skip("no usable font on this host")

    def fake_pick_font(_language: str, **_: object) -> Face:
        return chosen

    monkeypatch.setattr("songbird.utils.image.pick_font", fake_pick_font)
    return chosen


def test_load_image_rejects_unreadable_bytes() -> None:
    with pytest.raises(ImageTranslationError):
        load_image(b"not an image", max_side=1000)


def test_load_image_downscales_the_long_side() -> None:
    image = load_image(_png((4000, 2000)), max_side=1000)

    assert image.size == (1000, 500)


def test_render_draws_the_translation_over_the_original(_latin_font: Face) -> None:
    original = Image.open(BytesIO(_png())).convert("RGB")
    paragraph = _paragraph("Hallo", "Hallo Welt", Box(left=10, top=20, right=150, bottom=50))

    rendered = Image.open(BytesIO(render(original, [paragraph], "en"))).convert("RGB")

    assert rendered.size == original.size
    assert ImageChops.difference(original, rendered).getbbox() is not None
    assert paragraph.lines[0].font_size > 0
    assert not paragraph.lines[0].overflow


def test_render_skips_failed_translations(_latin_font: Face) -> None:
    original = Image.open(BytesIO(_png())).convert("RGB")
    paragraph = _paragraph(
        "Hello",
        "Error: failed to translate text",
        Box(left=10, top=20, right=150, bottom=50),
    )

    rendered = Image.open(BytesIO(render(original, [paragraph], "en"))).convert("RGB")

    assert ImageChops.difference(original, rendered).getbbox() is None


def test_render_requires_a_font(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("songbird.utils.image.pick_font", lambda _language, **_kwargs: None)

    with pytest.raises(ImageTranslationError):
        render(Image.new("RGB", (100, 50), (255, 255, 255)), [], "en")


def test_render_uses_a_plate_when_style_is_plate(_latin_font: Face) -> None:
    original = Image.new("RGB", (200, 100), (255, 255, 255))
    paragraph = _paragraph("Hi", "Hi", Box(left=10, top=20, right=150, bottom=50))

    rendered = Image.open(BytesIO(render(original, [paragraph], "en", style="plate"))).convert("RGB")

    pixel = rendered.getpixel((140, 45))
    assert isinstance(pixel, tuple)
    assert pixel[0] < 200


def test_render_falls_back_to_a_plate_for_an_unreliable_mask(_latin_font: Face) -> None:
    image = Image.new("RGB", (200, 100), (255, 255, 255))
    ImageDraw.Draw(image).rectangle((20, 20, 159, 59), fill=(210, 50, 90))
    paragraph = _paragraph("x", "A", Box(left=20, top=20, right=160, bottom=60))

    rendered = Image.open(BytesIO(render(image, [paragraph], "en"))).convert("RGB")

    assert not paragraph.lines[0].style.reliable
    pixel = rendered.getpixel((150, 25))
    assert isinstance(pixel, tuple)
    assert sum(pixel) < 150


def test_render_marks_overflow_when_text_cannot_fit(_latin_font: Face) -> None:
    paragraph = _paragraph(
        "x",
        "a very long translated sentence that cannot fit",
        Box(left=10, top=10, right=40, bottom=20),
    )

    render(Image.new("RGB", (200, 100), (255, 255, 255)), [paragraph], "en")

    assert paragraph.lines[0].overflow is True
    assert paragraph.lines[0].font_size > 0


def test_render_squeezes_a_long_word_before_shrinking(_latin_font: Face) -> None:
    text = "Startseite"
    font = ImageFont.truetype(_latin_font[0], 27, index=_latin_font[1])
    scratch = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = scratch.textbbox((0, 0), text, font=font, anchor="lm")
    natural_width = right - left
    box_width = round(natural_width * 0.88)
    box = Box(left=10, top=20, right=10 + box_width, bottom=50)
    paragraph = _paragraph("Home", text, box)

    render(Image.new("RGB", (300, 100), (255, 255, 255)), [paragraph], "en")

    assert paragraph.lines[0].font_size == 27
    assert not paragraph.lines[0].overflow


def test_render_centers_a_shortened_centered_paragraph(_latin_font: Face) -> None:
    image = Image.new("RGB", (200, 100), (255, 255, 255))
    first = TextLine(box=Box(left=40, top=20, right=160, bottom=45), text="Alpha")
    second = TextLine(box=Box(left=75, top=50, right=125, bottom=75), text="Beta")
    box = Box(left=40, top=20, right=160, bottom=75)
    paragraph = TextParagraph(lines=[first, second], box=box, text="Alpha Beta", translated="O")

    rendered = Image.open(BytesIO(render(image, [paragraph], "en"))).convert("RGB")
    pixels = np.asarray(rendered)
    ink = np.argwhere(np.any(pixels < 250, axis=2))
    assert len(ink) > 0
    columns = ink[:, 1]
    assert abs((float(columns.min()) + float(columns.max())) / 2 - 100.0) <= 2.0


def test_render_keeps_a_single_line_paragraph_on_one_line(_latin_font: Face) -> None:
    image = Image.new("RGB", (220, 220), (255, 255, 255))
    first = _paragraph("x", "Hello there", Box(left=10, top=20, right=100, bottom=50))
    second = _paragraph("y", "End", Box(left=10, top=140, right=100, bottom=170))

    rendered = Image.open(BytesIO(render(image, [first, second], "en"))).convert("RGB")
    pixels = np.asarray(rendered)
    gap = pixels[58:135, 5:140]
    assert not np.any(gap < 250)
    assert not first.lines[0].overflow


def test_render_handles_rotated_text(_latin_font: Face) -> None:
    image = Image.new("RGB", (220, 150), (255, 255, 255))
    box = Box(left=40, top=50, right=160, bottom=90, angle=math.radians(15))
    paragraph = _paragraph("Hallo", "Hallo Welt", box)

    rendered = Image.open(BytesIO(render(image, [paragraph], "en"))).convert("RGB")

    assert ImageChops.difference(image, rendered).getbbox() is not None
    assert paragraph.lines[0].font_size > 0


def test_render_supports_right_to_left_text(monkeypatch: pytest.MonkeyPatch) -> None:
    chosen = pick_font("ar")
    if chosen is None:
        pytest.skip("no Arabic font on this host")

    def fake_pick_font(_language: str, **_: object) -> Face:
        return chosen

    monkeypatch.setattr("songbird.utils.image.pick_font", fake_pick_font)
    image = Image.new("RGB", (320, 80), (255, 255, 255))
    paragraph = _paragraph("Hello world", "مرحبا بالعالم هذا اختبار", Box(left=10, top=20, right=300, bottom=60))

    rendered = Image.open(BytesIO(render(image, [paragraph], "ar"))).convert("RGB")

    assert ImageChops.difference(image, rendered).getbbox() is not None
    assert paragraph.lines[0].font_size > 0
