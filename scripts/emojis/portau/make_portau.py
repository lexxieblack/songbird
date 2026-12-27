"""Build the Portau emoji: slots, highlight states, Joker, and game logo.

Slots and the logo are crisp 128px transparent PNGs. The Joker is an animated
GIF with the same rise-and-flip timeline as the CARD_* emojis, plus a static
twin for settled boards.

    uv run scripts/emojis/portau/make_portau.py
    uv run scripts/emojis/portau/make_portau.py --size 96 --fps 16
    uv run scripts/emojis/portau/make_portau.py --font theme.ttf --texture paper.png
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import EMOJI_LIMIT, fit_font, save_gif

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = str(HERE / "output")

CANVAS = 128
SCALE = 1.0
SS = 4
CARD = (92, 128)
PEEK = 8
RADIUS = 8

REFERENCE = 128
WORKING = 512

FACE_FILL = (20, 16, 24, 255)
BACK_FILL = (10, 9, 13, 255)
SLOT_FILL = (17, 14, 21, 255)
SLOT_FILL_DIM = (23, 16, 24, 255)
SLOT_FILL_BRIGHT = (31, 18, 27, 255)
EMPTY_RIM = (88, 80, 102, 255)
EMPTY_KEYLINE = (52, 47, 62, 255)
DIM_RIM = (155, 40, 91, 255)
DIM_KEYLINE = (111, 34, 72, 255)
DIM_INK = (226, 128, 168, 255)
BRIGHT_RIM = (255, 124, 178, 255)
BRIGHT_KEYLINE = (237, 30, 121, 255)
BRIGHT_INK = (255, 224, 238, 255)
PINK = (237, 30, 121)
PINK_BRIGHT = (255, 120, 180)
PINK_PALE = (255, 214, 232)
RIM = (118, 110, 130, 255)

GRAIN_ALPHA = 10
TEXTURE_ALPHA = 76

RISE_MS = 500
BEAT_MS = 160
FLIP_MS = 250
HOLD_MS = 340

FONTS = (
    (str(HERE.parent / "assets/fonts/Anta-Regular.ttf"), 0),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 1),
    ("/System/Library/Fonts/HelveticaNeue.ttc", 1),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
)


def _configure(canvas: int) -> None:
    global CANVAS, SCALE, SS, CARD, PEEK
    CANVAS = canvas
    SCALE = canvas / REFERENCE
    SS = max(1, round(WORKING / canvas))
    CARD = (round(92 * SCALE), canvas)
    PEEK = max(1, round(8 * SCALE))


def _px(value: float) -> int:
    return max(1, round(value * SCALE * SS))


def _shape_mask(size: tuple[int, int], inset: int = 0) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (inset, inset, size[0] - 1 - inset, size[1] - 1 - inset),
        radius=max(1, _px(RADIUS) - inset),
        fill=255,
    )
    return mask


def _masked(layer: Image.Image, mask: Image.Image) -> Image.Image:
    out = layer.copy()
    out.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    return out


def _grain(size: tuple[int, int]) -> Image.Image:
    noise = Image.effect_noise(size, 18)
    alpha = Image.new("L", size, GRAIN_ALPHA)
    return Image.merge("RGBA", (noise, noise, noise, alpha))


def _add_grain_and_texture(
    layer: Image.Image,
    mask: Image.Image,
    texture: Image.Image | None,
) -> None:
    if texture is not None:
        overlay = texture.resize(layer.size, Image.Resampling.LANCZOS).convert("RGBA")
        overlay.putalpha(ImageChops.multiply(overlay.getchannel("A"), Image.new("L", layer.size, TEXTURE_ALPHA)))
        layer.alpha_composite(_masked(overlay, mask))
    layer.alpha_composite(_masked(_grain(layer.size), mask))


def _card_body(fill: tuple[int, int, int, int], texture: Image.Image | None) -> Image.Image:
    size = (CARD[0] * SS, CARD[1] * SS)
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(
        (0, 0, size[0] - 1, size[1] - 1),
        radius=_px(RADIUS),
        fill=fill,
        outline=RIM,
        width=SS,
    )
    _add_grain_and_texture(layer, _shape_mask(size), texture)
    return layer


def _keyline(size: tuple[int, int], colour: tuple[int, int, int, int], width: int) -> Image.Image:
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    inset = _px(9)
    ImageDraw.Draw(layer).rounded_rectangle(
        (inset, inset, size[0] - 1 - inset, size[1] - 1 - inset),
        radius=max(1, _px(RADIUS) - inset),
        outline=colour,
        width=width,
    )
    return layer


def _badge(
    card: Image.Image,
    digit: str,
    outline: tuple[int, int, int, int],
    ink: tuple[int, int, int, int],
    font_face: tuple[str, int],
) -> None:
    draw = ImageDraw.Draw(card)
    radius = _px(11)
    cx, cy = card.width - _px(21), _px(21)
    draw.ellipse(
        (cx - radius, cy - radius, cx + radius, cy + radius),
        fill=(26, 20, 30, 255),
        outline=outline,
        width=SS * 2,
    )
    font = fit_font(draw, digit, _px(14), _px(17), font_face)
    draw.text((cx, cy), digit, font=font, fill=ink, anchor="mm")


def _slot_card(kind: str, font_face: tuple[str, int], texture: Image.Image | None) -> Image.Image:
    """One 128px slot emoji: empty, dim 4-point, or bright 7-point."""
    work_w, work_h = CANVAS * SS, CANVAS * SS
    card_w, card_h = CARD[0] * SS, CARD[1] * SS
    x = (work_w - card_w) // 2
    canvas = Image.new("RGBA", (work_w, work_h), (0, 0, 0, 0))

    if kind in {"4", "7"}:
        glow_alpha = 105 if kind == "4" else 255
        glow = Image.new("RGBA", (work_w, work_h), (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow)
        spread = _px(4) if kind == "4" else _px(5)
        glow_colour = (*PINK, glow_alpha)
        glow_draw.rounded_rectangle(
            (x - spread, 0, x + card_w + spread, work_h - 1),
            radius=_px(RADIUS) + spread,
            outline=glow_colour,
            width=_px(3),
        )
        glow = glow.filter(ImageFilter.GaussianBlur(_px(4)))
        canvas.alpha_composite(glow)

    fill = {"empty": SLOT_FILL, "4": SLOT_FILL_DIM, "7": SLOT_FILL_BRIGHT}[kind]
    rim = {"empty": EMPTY_RIM, "4": DIM_RIM, "7": BRIGHT_RIM}[kind]
    keyline = {"empty": EMPTY_KEYLINE, "4": DIM_KEYLINE, "7": BRIGHT_KEYLINE}[kind]
    width = SS if kind == "empty" else SS * 2

    card = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle(
        (0, 0, card_w - 1, card_h - 1),
        radius=_px(RADIUS),
        fill=fill,
        outline=rim,
        width=width,
    )
    _add_grain_and_texture(card, _shape_mask(card.size), texture)

    # A recessed inner frame makes empty slots read as sockets rather than blank cards.
    inset = _px(11)
    draw.rounded_rectangle(
        (inset, inset, card_w - 1 - inset, card_h - 1 - inset),
        radius=max(1, _px(RADIUS) - inset),
        outline=(67, 60, 79, 255) if kind == "empty" else keyline,
        width=SS * 2,
    )
    card.alpha_composite(_keyline(card.size, keyline, SS * 2))

    if kind in {"4", "7"}:
        glow_alpha = 115 if kind == "4" else 230
        inner = Image.new("RGBA", card.size, (0, 0, 0, 0))
        inner_draw = ImageDraw.Draw(inner)
        inner_draw.rounded_rectangle(
            (_px(4), _px(4), card_w - 1 - _px(4), card_h - 1 - _px(4)),
            radius=max(1, _px(RADIUS)),
            outline=(*PINK, glow_alpha),
            width=_px(4),
        )
        inner = inner.filter(ImageFilter.GaussianBlur(_px(3)))
        card.alpha_composite(_masked(inner, _shape_mask(card.size)))

    if kind == "4":
        _badge(card, "4", DIM_RIM, DIM_INK, font_face)
    elif kind == "7":
        _badge(card, "7", BRIGHT_RIM, BRIGHT_INK, font_face)

    canvas.alpha_composite(card, (x, 0))
    return canvas.resize((CANVAS, CANVAS), Image.Resampling.LANCZOS)


def _star_points(cx: float, cy: float, outer: float, inner: float, points: int = 4) -> list[tuple[float, float]]:
    result = []
    for index in range(points * 2):
        angle = -math.pi / 2 + index * math.pi / points
        radius = outer if index % 2 == 0 else inner
        result.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    return result


def _joker_face(font_face: tuple[str, int], texture: Image.Image | None) -> Image.Image:
    card = _card_body(FACE_FILL, texture)
    card.alpha_composite(_keyline(card.size, (*PINK, 255), SS))

    draw = ImageDraw.Draw(card)
    width, height = card.size
    cx, cy = width / 2, height * 0.39
    draw.polygon(_star_points(cx, cy, _px(24), _px(7)), fill=(*PINK_BRIGHT, 255))
    draw.polygon(_star_points(cx, cy, _px(12), _px(3.5)), fill=(*PINK_PALE, 255))

    font = fit_font(draw, "JOKER", int(width * 0.72), int(height * 0.17), font_face)
    draw.text((width / 2, height * 0.72), "JOKER", font=font, fill=(*PINK, 255), anchor="mm")
    return card


def _back_card(font_face: tuple[str, int], texture: Image.Image | None) -> Image.Image:
    card = _card_body(BACK_FILL, texture)
    layer = Image.new("RGBA", card.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cx, cy = card.width / 2, card.height / 2
    for index, radius in enumerate(range(_px(8), int(card.height * 0.95), _px(7))):
        alpha = max(10, 58 - index * 5)
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            outline=(*PINK, alpha),
            width=SS,
        )
    card.alpha_composite(_masked(layer, _shape_mask(card.size, _px(9) + SS * 3)))
    card.alpha_composite(_keyline(card.size, (*PINK, 255), SS * 2))
    return card


def _ease_out(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


def _count(ms: int, fps: int, minimum: int = 1) -> int:
    return max(minimum, round(ms * fps / 1000))


def _phase_counts(fps: int) -> tuple[int, int, int, int]:
    target = round((RISE_MS + BEAT_MS + FLIP_MS + HOLD_MS) * fps / 1000)
    rise = _count(RISE_MS, fps, 2)
    beat = _count(BEAT_MS, fps)
    flip = _count(FLIP_MS, fps, 3)
    return rise, beat, flip, max(1, target - rise - beat - flip)


def _rise_offsets(count: int) -> list[float]:
    start = (CANVAS - CARD[1]) / 2
    travel = CANVAS - start - PEEK
    if count < 2:
        return [0.0]
    return [travel * (1.0 - _ease_out(index / (count - 1))) for index in range(count)]


def _frame(card: Image.Image, dy: float, scale_x: float = 1.0, scale_y: float = 1.0) -> Image.Image:
    image = card
    if (scale_x, scale_y) != (1.0, 1.0):
        image = card.resize(
            (max(2, round(card.width * scale_x)), max(2, round(card.height * scale_y))),
            Image.Resampling.LANCZOS,
        )
    canvas = Image.new("RGBA", (CANVAS * SS, CANVAS * SS), (0, 0, 0, 0))
    x = (canvas.width - image.width) // 2
    y = round((canvas.height - image.height) / 2 + dy * SS)
    canvas.alpha_composite(image, (x, y))
    return canvas.resize((CANVAS, CANVAS), Image.Resampling.LANCZOS)


def _flip_frames(back: Image.Image, face: Image.Image, count: int) -> list[Image.Image]:
    total = max(3, count)
    frames = []
    for index in range(total):
        progress = (index + 0.5) / total
        width = max(0.06, abs(math.cos(math.pi * progress)))
        frames.append(_frame(back if progress < 0.5 else face, 0.0, width, 1.0))
    return frames


def _joker_frames(font_face: tuple[str, int], texture: Image.Image | None, fps: int) -> list[Image.Image]:
    back = _back_card(font_face, texture)
    face = _joker_face(font_face, texture)
    rise, beat, flip, hold = _phase_counts(fps)
    frames = [_frame(back, dy) for dy in _rise_offsets(rise)]
    frames += [_frame(back, 0.0) for _ in range(beat)]
    frames += _flip_frames(back, face, flip)
    frames += [_frame(face, 0.0) for _ in range(hold)]
    return frames


def _mini_card(
    width: int,
    height: int,
    fill: tuple[int, int, int, int],
    rim: tuple[int, int, int, int],
    keyline_colour: tuple[int, int, int, int],
    *,
    letter: str | None,
    font_face: tuple[str, int] | None,
    texture: Image.Image | None,
) -> Image.Image:
    card = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)
    radius = max(1, round(width * 0.11))
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=radius, fill=fill, outline=rim, width=max(1, SS))
    inset = max(1, round(width * 0.12))
    draw.rounded_rectangle(
        (inset, inset, width - 1 - inset, height - 1 - inset),
        radius=max(1, radius - inset // 2),
        outline=keyline_colour,
        width=max(1, SS),
    )
    if texture is not None:
        mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius=radius, fill=255)
        _add_grain_and_texture(card, mask, texture)
    if letter is not None and font_face is not None:
        font = fit_font(draw, letter, int(width * 0.68), int(height * 0.58), font_face)
        draw.text((width / 2, height / 2), letter, font=font, fill=(*PINK, 255), anchor="mm")
        sparkle_cx, sparkle_cy = width * 0.79, height * 0.20
        outer = width * 0.10
        draw.polygon(_star_points(sparkle_cx, sparkle_cy, outer, outer * 0.3), fill=(*PINK_BRIGHT, 255))
    return card


def _logo(font_face: tuple[str, int], texture: Image.Image | None) -> Image.Image:
    work_w, work_h = CANVAS * SS, CANVAS * SS
    canvas = Image.new("RGBA", (work_w, work_h), (0, 0, 0, 0))
    centre = (work_w / 2, work_h / 2)
    width, height = round(54 * SCALE * SS), round(78 * SCALE * SS)

    glow = Image.new("RGBA", (work_w, work_h), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse(
        (work_w * 0.14, work_h * 0.14, work_w * 0.86, work_h * 0.86),
        fill=(*PINK, 70),
    )
    canvas.alpha_composite(glow.filter(ImageFilter.GaussianBlur(_px(10))))

    for angle, offset in ((-24, -_px(15)), (24, _px(15))):
        side = _mini_card(
            width,
            height,
            BACK_FILL,
            RIM,
            DIM_RIM,
            letter=None,
            font_face=None,
            texture=texture,
        )
        rotated = side.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
        canvas.alpha_composite(
            rotated,
            (round(centre[0] - rotated.width / 2 + offset), round(centre[1] - rotated.height / 2 + _px(3))),
        )

    front = _mini_card(
        width,
        height,
        FACE_FILL,
        BRIGHT_RIM,
        (*PINK, 255),
        letter="P",
        font_face=font_face,
        texture=texture,
    )
    canvas.alpha_composite(front, (round(centre[0] - front.width / 2), round(centre[1] - front.height / 2)))
    return canvas.resize((CANVAS, CANVAS), Image.Resampling.LANCZOS)


def _pick_font() -> tuple[str, int]:
    for face in FONTS:
        if Path(face[0]).is_file():
            return face
    raise SystemExit("No usable bold font found; pass --font /path/to/font.ttf")


def _save_png(frame: Image.Image, path: Path) -> int:
    frame.save(path, optimize=True)
    return path.stat().st_size


def _sheet(tiles: list[tuple[str, Image.Image]], path: Path, font_face: tuple[str, int]) -> None:
    columns = 3
    cell_w, cell_h = CANVAS + round(32 * SCALE), CANVAS + round(42 * SCALE)
    rows = math.ceil(len(tiles) / columns)
    sheet = Image.new("RGB", (columns * cell_w, rows * cell_h), (28, 26, 34))
    draw = ImageDraw.Draw(sheet)
    label_font = fit_font(draw, "slot_empty", round(96 * SCALE), max(8, round(18 * SCALE)), font_face)
    for index, (label, frame) in enumerate(tiles):
        column, row = index % columns, index // columns
        x, y = column * cell_w, row * cell_h
        pad = round(16 * SCALE)
        sheet.paste(Image.new("RGB", (CANVAS, CANVAS), (20, 18, 25)), (x + pad, y + pad))
        sheet.paste(frame, (x + pad, y + pad), frame)
        draw.text(
            (x + cell_w / 2, y + CANVAS + round(24 * SCALE)),
            label,
            font=label_font,
            fill=(190, 184, 200),
            anchor="mm",
        )
    sheet.save(path, optimize=True)


def _human(size: int) -> str:
    return f"{size / 1024:.1f} KB"


def _build(args: argparse.Namespace) -> int:
    if not 32 <= args.size <= 512:
        raise SystemExit("--size must be between 32 and 512")
    if not 1 <= args.fps <= 50:
        raise SystemExit("--fps must be between 1 and 50")

    _configure(args.size)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    font_face = (args.font, 0) if args.font else _pick_font()
    texture = Image.open(args.texture).convert("RGBA") if args.texture else None

    sizes: list[tuple[str, int]] = []
    tiles: list[tuple[str, Image.Image]] = []

    slots = (
        ("slot_empty", "empty"),
        ("slot_4", "4"),
        ("slot_7", "7"),
    )
    for label, kind in slots:
        frame = _slot_card(kind, font_face, texture)
        path = out / f"portau_{label}.png"
        sizes.append((path.name, _save_png(frame, path)))
        tiles.append((label, frame))

    frames = _joker_frames(font_face, texture, args.fps)
    gif_path = out / "portau_joker.gif"
    gif_size = save_gif(frames, gif_path, args.fps, args.loop, CANVAS, palette_samples=frames, palette_columns=4)
    static_path = out / "portau_joker_static.png"
    sizes.append((gif_path.name, gif_size))
    sizes.append((static_path.name, _save_png(frames[-1], static_path)))
    tiles.append(("joker", frames[-1]))

    logo = _logo(font_face, texture)
    logo_path = out / "portau_logo.png"
    sizes.append((logo_path.name, _save_png(logo, logo_path)))
    tiles.append(("logo", logo))

    if args.sheet:
        sheet_path = out / "portau_sheet.png"
        _sheet(tiles, sheet_path, font_face)
        sizes.append((sheet_path.name, sheet_path.stat().st_size))

    print(f"\n{out}")
    width = max(len(name) for name, _ in sizes)
    over = False
    for name, size in sizes:
        flag = ""
        if size > EMOJI_LIMIT:
            flag = "  OVER 256 KB"
            over = True
        print(f"  {name:<{width}}  {_human(size):>9}{flag}")
    if over:
        print("\nAt least one file is too big for a Discord emoji; lower --fps, --size, or drop the grain.")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=DEFAULT_OUT, help="output directory")
    parser.add_argument("--font", default="", help="bold TTF/TTC to draw the ranks")
    parser.add_argument("--texture", default="", help="optional paper texture blended over the card body")
    parser.add_argument("--size", type=int, default=128, help="square canvas in px; the card fills the height")
    parser.add_argument("--fps", type=int, default=12, help="only changes how many frames carry the fixed 1.25s timeline")
    parser.add_argument("--loop", type=int, default=-1, help="Netscape repeat count: -1 plays once, 0 loops forever")
    parser.add_argument("--sheet", dest="sheet", action="store_true", default=True)
    parser.add_argument("--no-sheet", dest="sheet", action="store_false")
    return _build(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
