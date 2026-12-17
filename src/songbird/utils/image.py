"""Decode, redraw, and re-encode images for in-place translation."""

import io
import math
from collections.abc import Sequence
from typing import NamedTuple

from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError, features

from songbird.models.image_translation import ImageTranslationError
from songbird.models.ocr import Color, TextLine, TextParagraph, TextStyle
from songbird.utils import inpaint, text_style
from songbird.utils.fonts import Face, pick_font
from songbird.utils.ocr import is_cjk

MIN_FONT_SIZE = 8
MAX_INITIAL_SIZE_FACTOR = 0.9
SQUEEZE_MIN_FACTOR = 0.75
LINE_SPACING = 1.1
TILE_PAD = 4
OUTPUT_LIMIT_BYTES = 8 * 1024 * 1024
RTL_LANGUAGES = frozenset({"ar", "fa", "he", "ur", "ps", "sd", "yi", "dv", "ckb"})
_HAS_RAQM = bool(features.check("raqm"))

# Reject decompression bombs before Pillow allocates the pixels.
Image.MAX_IMAGE_PIXELS = 40_000_000


class _ParagraphLayout(NamedTuple):
    font: ImageFont.FreeTypeFont
    lines: list[str]
    widths: list[float]
    heights: list[float]
    centers: list[float]
    overflow: bool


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


def render(image: Image.Image, paragraphs: Sequence[TextParagraph], language: str, style: str = "auto") -> bytes:
    """Draw each paragraph's translation where its original text was and return encoded bytes."""
    base_face = pick_font(language)
    if base_face is None:
        raise ImageTranslationError("No font is installed that can draw this language.")

    active_paragraphs = [paragraph for paragraph in paragraphs if paragraph.lines and _renderable_paragraph(paragraph)]
    active_lines = [line for paragraph in active_paragraphs for line in paragraph.lines]
    for line in active_lines:
        text_style.analyze_line(image, line)
    paragraph_styles = [_paragraph_style(paragraph.lines) for paragraph in active_paragraphs]
    erase_lines = [
        line
        for paragraph, paragraph_style in zip(active_paragraphs, paragraph_styles, strict=True)
        if paragraph_style.reliable
        for line in paragraph.lines
    ]

    canvas = inpaint.erase(image, erase_lines)
    is_plate = style == "plate"
    frames = [_paragraph_frame(paragraph.lines) for paragraph in active_paragraphs]
    for paragraph, frame, paragraph_style in zip(active_paragraphs, frames, paragraph_styles, strict=True):
        _draw_paragraph(
            canvas,
            paragraph,
            paragraph.lines,
            language,
            base_face,
            is_plate or not paragraph_style.reliable,
            frame,
            paragraph_style,
        )

    return _encode(canvas.convert("RGB"))


def _renderable_paragraph(paragraph: TextParagraph) -> bool:
    return bool(paragraph.translated.strip()) and not paragraph.translated.startswith("Error:")


def _draw_paragraph(
    canvas: Image.Image,
    paragraph: TextParagraph,
    lines: list[TextLine],
    language: str,
    base_face: Face,
    is_plate: bool,
    frame: tuple[float, float, float, float, float],
    paragraph_style: TextStyle,
) -> None:
    text = " ".join(paragraph.translated.split())
    if not text:
        return
    rtl = language in RTL_LANGUAGES
    direction = "rtl" if rtl and _HAS_RAQM else None
    face = pick_font(language, bold=paragraph_style.bold, italic=paragraph_style.italic) or base_face

    center_x, center_y, width, height, angle = frame
    width, height = max(1.0, width), max(1.0, height)
    local = _local_lines(lines, center_x, center_y, width, height, angle)
    alignment = _alignment(local, [line.box.height for line in lines], rtl)
    original_centers = [item[2] for item in local]
    target_heights = [line.box.height for line in lines]

    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    stroke_width = 0
    stroke_color: Color | None = None
    shadow = False
    shadow_color: Color | None = None
    if not is_plate:
        text_color = paragraph_style.text_color
        if _color_distance(text_color, paragraph_style.background_color) < 40:
            text_color = _contrast_color(paragraph_style.background_color)
        fill: tuple[int, int, int, int] = (*text_color, 255)
        stroke_width = max(0, int(round(paragraph_style.stroke_width)))
        if stroke_width:
            stroke_color = paragraph_style.stroke_color or _contrast_color(text_color)
        shadow = paragraph_style.shadow
        shadow_color = paragraph_style.shadow_color
    else:
        fill = (255, 255, 255, 255)
        stroke_width = 0

    layout = _layout_paragraph(
        measure,
        text,
        len(lines),
        target_heights,
        original_centers,
        alignment,
        face,
        width,
        height,
        height,
        stroke_width,
        direction,
    )
    if layout is None:
        return

    draw_height = max(
        height,
        max((center + line_height / 2 for center, line_height in zip(layout.centers, layout.heights, strict=True)), default=height),
    )
    if abs(angle) > 1e-4:
        draw_height = height
    tile_width = math.ceil(width) + 2 * TILE_PAD
    tile_height = math.ceil(draw_height) + 2 * TILE_PAD
    tile = Image.new("RGBA", (tile_width, tile_height), (0, 0, 0, 0))
    tile_draw = ImageDraw.Draw(tile)
    if is_plate:
        tile_draw.rounded_rectangle(
            (max(0, TILE_PAD - 2), max(0, TILE_PAD - 2), TILE_PAD + width + 2, TILE_PAD + draw_height + 2),
            radius=3,
            fill=(0, 0, 0, 200),
        )

    overflow = layout.overflow
    stroke_fill: tuple[int, int, int, int] | None = None
    if stroke_width and stroke_color is not None:
        stroke_fill = (*stroke_color, 255)

    for index, text_line in enumerate(layout.lines):
        center_y_local = TILE_PAD + layout.centers[index]
        extra_overflow = _draw_text_line(
            tile,
            tile_draw,
            text_line,
            layout.font,
            layout.widths[index],
            width,
            center_y_local,
            alignment,
            fill,
            stroke_width,
            stroke_fill,
            shadow,
            shadow_color,
            direction,
        )
        overflow = overflow or extra_overflow

    for line in lines:
        line.font_size = int(layout.font.size)
        line.overflow = overflow

    if abs(angle) > 1e-4:
        rotated = tile.rotate(-math.degrees(angle), expand=True, resample=Image.Resampling.BICUBIC)
        destination = (round(center_x - rotated.width / 2), round(center_y - rotated.height / 2))
        canvas.paste(rotated, destination, rotated)
    else:
        destination = (
            round(center_x - width / 2 - TILE_PAD),
            round(center_y - height / 2 - TILE_PAD),
        )
        canvas.paste(tile, destination, tile)


def _layout_paragraph(
    measure: ImageDraw.ImageDraw,
    text: str,
    line_count: int,
    target_heights: list[float],
    original_centers: list[float],
    alignment: str,
    face: Face,
    width: float,
    height: float,
    available_height: float,
    stroke_width: int,
    direction: str | None,
) -> _ParagraphLayout | None:
    initial_size = max(
        MIN_FONT_SIZE,
        int(round((sorted(target_heights)[len(target_heights) // 2] if target_heights else 16.0) * MAX_INITIAL_SIZE_FACTOR)),
    )
    single_line = line_count == 1
    cache: dict[int, tuple[ImageFont.FreeTypeFont, list[str], list[tuple[float, float]]]] = {}

    def build(size: int) -> tuple[ImageFont.FreeTypeFont, list[str], list[tuple[float, float]]]:
        cached = cache.get(size)
        if cached is not None:
            return cached
        font = ImageFont.truetype(face[0], size, index=face[1])
        wrapped = [text] if single_line else _wrap_text(measure, text, font, width, direction)
        metrics = [_measure_line(measure, item, font, stroke_width, direction) for item in wrapped]
        cache[size] = (font, wrapped, metrics)
        return font, wrapped, metrics

    def block_metrics(metrics: list[tuple[float, float]]) -> tuple[float, float, float]:
        line_span = max((item[1] for item in metrics), default=0.0) or 1.0
        step = max(1.0, line_span * LINE_SPACING)
        return line_span, step, line_span + (len(metrics) - 1) * step

    def same_fits(wrapped: list[str], metrics: list[tuple[float, float]]) -> bool:
        if not wrapped or len(wrapped) > line_count:
            return False
        for index, (line_width, line_height) in enumerate(metrics):
            if line_width > width / SQUEEZE_MIN_FACTOR + 0.5:
                return False
            if line_height > target_heights[index] + 1.0:
                return False
        return True

    def block_fits(wrapped: list[str], metrics: list[tuple[float, float]]) -> bool:
        if single_line or not wrapped:
            return False
        if any(item[0] > width / SQUEEZE_MIN_FACTOR + 0.5 for item in metrics):
            return False
        _, _, block_height = block_metrics(metrics)
        return block_height <= available_height + 0.5

    def mode_for(size: int) -> str | None:
        _, wrapped, metrics = build(size)
        if same_fits(wrapped, metrics):
            return "same"
        if block_fits(wrapped, metrics):
            return "block"
        return None

    low, high = MIN_FONT_SIZE, initial_size
    best_size: int | None = None
    best_mode: str | None = None
    while low <= high:
        middle = (low + high) // 2
        mode = mode_for(middle)
        if mode is not None:
            best_size, best_mode = middle, mode
            low = middle + 1
        else:
            high = middle - 1

    if best_size is not None and best_mode is not None:
        font, wrapped, metrics = build(best_size)
        if not wrapped:
            return None
        if best_mode == "same":
            centers = _mapped_centers(len(wrapped), line_count, alignment, original_centers, height)
        else:
            line_span, step, _ = block_metrics(metrics)
            centers = [line_span / 2 + index * step for index in range(len(wrapped))]
        return _ParagraphLayout(
            font=font,
            lines=wrapped,
            widths=[item[0] for item in metrics],
            heights=[item[1] for item in metrics],
            centers=centers,
            overflow=False,
        )

    font, wrapped, metrics = build(MIN_FONT_SIZE)
    if not wrapped:
        return None
    line_span, step, _ = block_metrics(metrics)
    if len(wrapped) > line_count:
        maximum_lines = max(1, int((available_height - line_span) // step) + 1) if available_height >= line_span else 1
        if maximum_lines < len(wrapped):
            wrapped = wrapped[:maximum_lines]
            metrics = metrics[:maximum_lines]
        centers = [line_span / 2 + index * step for index in range(len(wrapped))]
        return _ParagraphLayout(
            font=font,
            lines=wrapped,
            widths=[item[0] for item in metrics],
            heights=[item[1] for item in metrics],
            centers=centers,
            overflow=True,
        )

    centers = _mapped_centers(len(wrapped), line_count, alignment, original_centers, height)
    return _ParagraphLayout(
        font=font,
        lines=wrapped,
        widths=[item[0] for item in metrics],
        heights=[item[1] for item in metrics],
        centers=centers,
        overflow=True,
    )


def _mapped_centers(
    count: int,
    line_count: int,
    alignment: str,
    original_centers: list[float],
    height: float,
) -> list[float]:
    if count == line_count:
        return list(original_centers[:count])
    if alignment == "center":
        pitch = _line_pitch(original_centers)
        return [height / 2 + (index - (count - 1) / 2) * pitch for index in range(count)]
    return list(original_centers[:count])


def _line_pitch(centers: list[float]) -> float:
    gaps = [following - current for current, following in zip(centers, centers[1:], strict=False) if following > current]
    if not gaps:
        return 1.0
    ordered = sorted(gaps)
    return ordered[len(ordered) // 2]


def _draw_text_line(
    tile: Image.Image,
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    line_width: float,
    box_width: float,
    center_y: float,
    alignment: str,
    fill: tuple[int, int, int, int],
    stroke_width: int,
    stroke_fill: tuple[int, int, int, int] | None,
    shadow: bool,
    shadow_color: Color | None,
    direction: str | None,
) -> bool:
    overflow = False
    if line_width > box_width + 0.5:
        factor = max(SQUEEZE_MIN_FACTOR, box_width / max(line_width, 1.0))
        target_width = max(1, round(line_width * factor))
        if target_width > box_width + 1:
            overflow = True
        content = _render_line_image(text, font, fill, stroke_width, stroke_fill, shadow, shadow_color, direction)
        if content is not None:
            resized = content.resize((target_width, content.height), Image.Resampling.LANCZOS)
            if alignment == "center":
                x = TILE_PAD + box_width / 2 - resized.width / 2
            elif alignment == "right":
                x = TILE_PAD + box_width - resized.width
            else:
                x = TILE_PAD
            y = center_y - resized.height / 2
            tile.paste(resized, (round(x), round(y)), resized)
        return overflow

    if alignment == "center":
        anchor = "mm"
        x = TILE_PAD + box_width / 2
    elif alignment == "right":
        anchor = "rm"
        x = TILE_PAD + box_width
    else:
        anchor = "lm"
        x = TILE_PAD
    _draw_styled_text(draw, (x, center_y), text, font, fill, anchor, stroke_width, stroke_fill, shadow, shadow_color, direction)
    return overflow


def _render_line_image(
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    stroke_width: int,
    stroke_fill: tuple[int, int, int, int] | None,
    shadow: bool,
    shadow_color: Color | None,
    direction: str | None,
) -> Image.Image | None:
    scratch = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = scratch.textbbox(
        (0, 0), text, font=font, anchor="lm", stroke_width=stroke_width, direction=direction
    )
    shadow_offset = _shadow_offset(font) if shadow else 0
    margin = 2
    size = (
        max(1, math.ceil(right - left) + shadow_offset + 2 * margin),
        max(1, math.ceil(bottom - top) + shadow_offset + 2 * margin),
    )
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    _draw_styled_text(
        draw,
        (margin - left, margin - top),
        text,
        font,
        fill,
        "lm",
        stroke_width,
        stroke_fill,
        shadow,
        shadow_color,
        direction,
    )
    content_box = layer.getbbox()
    if content_box is None:
        return None
    return layer.crop(content_box)


def _draw_styled_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    anchor: str,
    stroke_width: int,
    stroke_fill: tuple[int, int, int, int] | None,
    shadow: bool,
    shadow_color: Color | None,
    direction: str | None,
) -> None:
    if shadow:
        offset = _shadow_offset(font)
        color = shadow_color or (0, 0, 0)
        draw.text(
            (xy[0] + offset, xy[1] + offset),
            text,
            font=font,
            fill=(*color, 150),
            anchor=anchor,
            direction=direction,
        )
    draw.text(
        xy,
        text,
        font=font,
        fill=fill,
        anchor=anchor,
        stroke_width=stroke_width,
        stroke_fill=stroke_fill,
        direction=direction,
    )


def _shadow_offset(font: ImageFont.FreeTypeFont) -> int:
    return max(1, round(font.size * 0.05))


def _measure_line(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    stroke_width: int,
    direction: str | None,
) -> tuple[float, float]:
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font, anchor="lm", stroke_width=stroke_width, direction=direction)
    return max(0.0, right - left), max(0.0, bottom - top)


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: float,
    direction: str | None,
) -> list[str]:
    lines: list[str] = []
    for paragraph in text.splitlines() or [text]:
        collapsed = " ".join(paragraph.split())
        if not collapsed:
            continue
        if _breaks_anywhere(collapsed):
            lines.extend(_wrap_chars(draw, collapsed, font, max_width, direction))
        else:
            lines.extend(_wrap_words(draw, collapsed, font, max_width, direction))
    return lines


def _wrap_words(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: float,
    direction: str | None,
) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if _text_width(draw, candidate, font, direction) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _wrap_chars(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: float,
    direction: str | None,
) -> list[str]:
    lines: list[str] = []
    current = ""
    for character in text:
        candidate = current + character
        if not current or _text_width(draw, candidate, font, direction) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = character
    if current:
        lines.append(current)
    return lines


def _text_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    direction: str | None,
) -> float:
    return float(draw.textlength(text, font=font, direction=direction))


def _breaks_anywhere(text: str) -> bool:
    return any(
        is_cjk(char)
        or 0x0E00 <= ord(char) <= 0x0E7F  # Thai
        or 0x0E80 <= ord(char) <= 0x0EFF  # Lao
        or 0x1000 <= ord(char) <= 0x109F  # Myanmar
        or 0x1780 <= ord(char) <= 0x17FF  # Khmer
        for char in text
    )


def _paragraph_frame(lines: Sequence[TextLine]) -> tuple[float, float, float, float, float]:
    angles = sorted(line.box.angle for line in lines)
    angle = angles[len(angles) // 2]
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    perp_x, perp_y = -sin_a, cos_a
    along: list[float] = []
    across: list[float] = []
    for line in lines:
        for x, y in line.box.corners():
            along.append(x * cos_a + y * sin_a)
            across.append(x * perp_x + y * perp_y)
    u_min, u_max = min(along), max(along)
    v_min, v_max = min(across), max(across)
    u_mid, v_mid = (u_min + u_max) / 2, (v_min + v_max) / 2
    center_x = u_mid * cos_a + v_mid * perp_x
    center_y = u_mid * sin_a + v_mid * perp_y
    return center_x, center_y, max(1.0, u_max - u_min), max(1.0, v_max - v_min), angle


def _local_lines(
    lines: Sequence[TextLine],
    center_x: float,
    center_y: float,
    width: float,
    height: float,
    angle: float,
) -> list[tuple[float, float, float]]:
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    perp_x, perp_y = -sin_a, cos_a
    u_mid = center_x * cos_a + center_y * sin_a
    v_mid = center_x * perp_x + center_y * perp_y
    result: list[tuple[float, float, float]] = []
    for line in lines:
        along = [x * cos_a + y * sin_a for x, y in line.box.corners()]
        across = [x * perp_x + y * perp_y for x, y in line.box.corners()]
        left = min(along) - u_mid + width / 2
        right = max(along) - u_mid + width / 2
        center = (min(across) + max(across)) / 2 - v_mid + height / 2
        result.append((left, right, center))
    return result


def _alignment(local: Sequence[tuple[float, float, float]], heights: Sequence[float], rtl: bool) -> str:
    if len(local) <= 1:
        return "right" if rtl else "left"
    median_height = sorted(heights)[len(heights) // 2]
    tolerance = max(2.0, 0.12 * median_height)
    lefts = [item[0] for item in local]
    rights = [item[1] for item in local]
    centers = [(item[0] + item[1]) / 2 for item in local]
    left_variation = max(lefts) - min(lefts)
    right_variation = max(rights) - min(rights)
    center_variation = max(centers) - min(centers)
    if left_variation <= tolerance and right_variation <= tolerance:
        return "left"
    if center_variation <= tolerance:
        return "center"
    if right_variation <= tolerance:
        return "right"
    if left_variation <= tolerance:
        return "left"
    return "right" if rtl else "left"


def _paragraph_style(lines: Sequence[TextLine]) -> TextStyle:
    if len(lines) == 1:
        return lines[0].style
    styles = [line.style for line in lines]

    def median_color(values: list[Color]) -> Color:
        middle = sorted(values)
        return middle[len(middle) // 2]

    stroke = next((item for item in styles if item.stroke_width > 0), None)
    return styles[0].model_copy(
        update={
            "text_color": median_color([item.text_color for item in styles]),
            "background_color": median_color([item.background_color for item in styles]),
            "bold": sum(1 for item in styles if item.bold) * 2 >= len(styles),
            "italic": sum(1 for item in styles if item.italic) * 2 >= len(styles),
            "stroke_width": max(item.stroke_width for item in styles),
            "stroke_color": stroke.stroke_color if stroke is not None else None,
            "shadow": any(item.shadow for item in styles),
            "shadow_color": next((item.shadow_color for item in styles if item.shadow_color is not None), None),
            "reliable": all(item.reliable for item in styles),
            "font_size": sorted(item.font_size for item in styles)[len(styles) // 2],
        }
    )


def _color_distance(first: Color, second: Color) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(first, second, strict=True)))


def _contrast_color(background: Color) -> Color:
    luminance = 0.2126 * background[0] + 0.7152 * background[1] + 0.0722 * background[2]
    return (17, 17, 17) if luminance > 140 else (245, 245, 245)


def _encode(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    if buffer.tell() <= OUTPUT_LIMIT_BYTES:
        return buffer.getvalue()

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()
