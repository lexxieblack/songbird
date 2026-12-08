from io import BytesIO

import pytest
from PIL import Image, ImageChops

from songbird.models.image_translation import ImageTranslationError
from songbird.utils.fonts import pick_font
from songbird.utils.image import load_image, render
from songbird.utils.ocr import TextBox


def _png(size: tuple[int, int] = (200, 100), color: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def test_load_image_rejects_unreadable_bytes() -> None:
    with pytest.raises(ImageTranslationError):
        load_image(b"not an image", max_side=1000)


def test_load_image_downscales_the_long_side() -> None:
    image = load_image(_png((4000, 2000)), max_side=1000)

    assert image.size == (1000, 500)


def test_render_draws_the_translation_over_the_original(monkeypatch: pytest.MonkeyPatch) -> None:
    face = pick_font("en")
    if face is None:
        pytest.skip("no usable font on this host")
    monkeypatch.setattr("songbird.utils.image.pick_font", lambda _language: face)

    original = Image.open(BytesIO(_png())).convert("RGB")
    boxes = [TextBox(top=20, left=10, bottom=50, right=150, text="Hallo", translated="Hallo Welt")]

    rendered = Image.open(BytesIO(render(original, boxes, "en"))).convert("RGB")

    assert rendered.size == original.size
    assert ImageChops.difference(original, rendered).getbbox() is not None
    assert boxes[0].font_size > 0


def test_render_skips_failed_translations(monkeypatch: pytest.MonkeyPatch) -> None:
    face = pick_font("en")
    if face is None:
        pytest.skip("no usable font on this host")
    monkeypatch.setattr("songbird.utils.image.pick_font", lambda _language: face)

    original = Image.open(BytesIO(_png())).convert("RGB")
    boxes = [TextBox(top=20, left=10, bottom=50, right=150, text="Hello", translated="Error: failed to translate text")]

    rendered = Image.open(BytesIO(render(original, boxes, "en"))).convert("RGB")

    assert ImageChops.difference(original, rendered).getbbox() is None


def test_render_requires_a_font(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("songbird.utils.image.pick_font", lambda _language: None)

    with pytest.raises(ImageTranslationError):
        render(Image.new("RGB", (100, 50), (255, 255, 255)), [], "en")


def test_render_uses_a_plate_when_style_is_plate(monkeypatch: pytest.MonkeyPatch) -> None:
    face = pick_font("en")
    if face is None:
        pytest.skip("no usable font on this host")
    monkeypatch.setattr("songbird.utils.image.pick_font", lambda _language: face)

    original = Image.new("RGB", (200, 100), (255, 255, 255))
    boxes = [TextBox(top=20, left=10, bottom=50, right=150, text="Hi", translated="Hi")]

    rendered = Image.open(BytesIO(render(original, boxes, "en", style="plate"))).convert("RGB")

    pixel = rendered.getpixel((140, 45))
    assert isinstance(pixel, tuple)
    assert pixel[0] < 200


def test_render_marks_overflow_when_text_cannot_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    face = pick_font("en")
    if face is None:
        pytest.skip("no usable font on this host")
    monkeypatch.setattr("songbird.utils.image.pick_font", lambda _language: face)

    boxes = [
        TextBox(
            top=10,
            left=10,
            bottom=20,
            right=40,
            text="x",
            translated="a very long translated sentence that cannot fit",
        )
    ]

    render(Image.new("RGB", (200, 100), (255, 255, 255)), boxes, "en")

    assert boxes[0].overflow is True
