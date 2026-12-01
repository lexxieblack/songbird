"""Decode, redraw, and re-encode images for in-place translation."""

import io
from typing import TYPE_CHECKING, cast

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageStat, UnidentifiedImageError

from songbird.models.image_translation import ImageTranslationError
from songbird.utils.fonts import pick_font
from songbird.utils.ocr import TextBox

if TYPE_CHECKING:
    from songbird.utils.fonts import Face

MIN_FONT_SIZE = 10
TEXTURE_STDDEV = 12
OUTPUT_LIMIT_BYTES = 8 * 1024 * 1024

# Reject decompression bombs before Pillow allocates the pixels.
Image.MAX_IMAGE_PIXELS = 40_000_000


def load_image(data: bytes, max_side: int) -> Image.Image:
    """Decode user bytes, honour EXIF rotation, and downscale for OCR and rendering."""
    try:
        with Image.open(io.BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as e:
        raise ImageTranslationError("That file is not an image I can read.") from e

    if max(image.size) > max_side:
        scale = max_side / max(image.size)
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    return image


def render(image: Image.Image, boxes: list[TextBox], language: str, style: str = "auto") -> bytes:
    """Draw each translation over its original text and return encoded image bytes."""
    face = pick_font(language)
    if face is None:
        raise ImageTranslationError("No font is installed that can draw this language.")

    canvas = image.convert("RGBA")
    draw = ImageDraw.Draw(canvas, "RGBA")
    pad = 2 if style == "cover" else 4

    for box in boxes:
        if not box.translated or box.translated.startswith("Error:"):
            continue
        left = max(0, box.left - pad)
        top = max(0, box.top - pad)
        right = min(image.width, box.right + pad)
        bottom = min(image.height, box.bottom + pad)
        width, height = right - left, bottom - top
        if width < 8 or height < 8:
            continue

        if style == "plate" or (style == "auto" and _looks_textured(image, (left, top, right, bottom))):
            draw.rounded_rectangle((left, top, right, bottom), radius=3, fill=(0, 0, 0, 155))
            ink = (255, 255, 255, 255)
        else:
            patch = _background_patch(canvas, (left, top, right, bottom))
            canvas.paste(patch, (left, top))
            background = cast("tuple[int, int, int]", patch.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0)))
            ink = (17, 17, 17, 255) if _luminance(background) > 140 else (245, 245, 245, 255)

        font, lines, line_height, overflow = _fit_text(draw, box.translated, width, height, face)
        box.font_size, box.overflow = int(font.size), overflow
        y = top
        for line in lines:
            draw.text((left, y), line, font=font, fill=ink)
            y += line_height

    return _encode(canvas.convert("RGB"))


def _fit_text(
    draw: ImageDraw.ImageDraw, text: str, width: int, height: int, face: "Face"
) -> tuple[ImageFont.FreeTypeFont, list[str], int, bool]:
    max_width = max(width, 8)
    words = text.split()

    def widest_word_fits(font: ImageFont.FreeTypeFont) -> bool:
        # Latin words must not be split mid-word; CJK has no spaces and may break anywhere.
        return not words or all(draw.textlength(word, font=font) <= max_width for word in words)

    size = max(MIN_FONT_SIZE, int(height * 0.85))
    while size > MIN_FONT_SIZE:
        font = _font(face, size)
        lines = _wrap_text(draw, text, font, max_width)
        line_height = int(draw.textbbox((0, 0), "Ag", font=font)[3] * 1.12)
        if widest_word_fits(font) and line_height * len(lines) <= height:
            return font, lines, line_height, False
        size -= 1

    font = _font(face, MIN_FONT_SIZE)
    lines = _wrap_text(draw, text, font, max_width)
    line_height = int(draw.textbbox((0, 0), "Ag", font=font)[3] * 1.12)
    return font, lines[: max(1, height // max(line_height, 1))], line_height, True


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    """Greedy wrap that also works for CJK, where there are no spaces to break on."""
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        current = ""
        for char in paragraph:
            if not current or draw.textlength(current + char, font=font) <= max_width:
                current += char
                continue
            cut = current.rfind(" ")
            if cut > 0:
                lines.append(current[:cut])
                current = current[cut + 1 :] + char
            else:
                lines.append(current)
                current = char
        lines.append(current)
    return [line for line in lines if line.strip()]


def _font(face: "Face", size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(face[0], size, index=face[1])


def _looks_textured(image: Image.Image, box: tuple[int, int, int, int]) -> bool:
    """Sample the bands above and below the box; busy pixels mean a flat fill will look pasted."""
    left, top, right, bottom = box
    bands = [
        image.crop((left, max(0, top - 4), right, max(1, top))),
        image.crop((left, min(image.height - 1, bottom), right, min(image.height, bottom + 4))),
    ]
    deviations = [ImageStat.Stat(band.convert("L")).stddev[0] for band in bands if band.width and band.height]
    return bool(deviations) and max(deviations) > TEXTURE_STDDEV


def _background_patch(image: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    """Fill the box by stretching the bands just above and below it, so gradients stay gradients."""
    left, top, right, bottom = box
    width, height = max(1, right - left), max(1, bottom - top)
    upper = image.crop((left, max(0, top - 3), right, max(1, top))).convert("RGB").resize((1, 1), Image.Resampling.BOX)
    lower = image.crop((left, min(image.height - 1, bottom), right, min(image.height, bottom + 3)))
    lower = lower.convert("RGB").resize((1, 1), Image.Resampling.BOX)
    start = cast("tuple[int, int, int]", upper.getpixel((0, 0)))
    end = cast("tuple[int, int, int]", lower.getpixel((0, 0)))

    strip = Image.new("RGB", (1, height))
    for y in range(height):
        mix = y / max(1, height - 1)
        strip.putpixel((0, y), tuple(round(a + (b - a) * mix) for a, b in zip(start, end, strict=True)))
    return strip.resize((width, height))


def _luminance(color: tuple[int, int, int]) -> float:
    return 0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2]


def _encode(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    if buffer.tell() <= OUTPUT_LIMIT_BYTES:
        return buffer.getvalue()

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()
