"""Build the Songbird playing-card emoji: transparent 128px animated GIFs.

Faces are suitless: one giant rank on a charcoal card. Backs come in three
motifs so one can be picked by eye. Everything is drawn at 4x and downsampled,
because 128px leaves little room for antialiasing.

    uv run scripts/emojis/cards/make_cards.py
    uv run scripts/emojis/cards/make_cards.py --only A,K,back --no-sheet
    uv run scripts/emojis/cards/make_cards.py --texture paper.png --font theme.ttf

GIF transparency is one bit, so there is no soft drop shadow: the card carries
depth with a slight scale-up during the flip instead.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
BACKS = ("s", "lattice", "rings")

CANVAS = 128  # the design canvas; _configure() rescales everything from it
SCALE = 1.0
SS = 4  # supersample factor, shrinks as the canvas grows
CARD = (92, 128)  # full canvas height, so the emoji has no dead band above or below
RADIUS = 8
PEEK = 8  # px of card visible on frame 1, so the picker thumbnail is not blank

REFERENCE = 128
WORKING = 512  # supersampled frame budget, keeps a 512px canvas at 1x

FACE_FILL = (20, 16, 24, 255)
BACK_FILL = (10, 9, 13, 255)
PINK = (237, 30, 121)
FACE_INK = (*PINK, 255)
RIM = (118, 110, 130, 255)

DEFAULT_BACK = "rings"

GRAIN_ALPHA = 10
TEXTURE_ALPHA = 76

RISE_MS = 500
BEAT_MS = 160
FLIP_MS = 250
HOLD_MS = 340
EMOJI_LIMIT = 256 * 1024

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = str(HERE / "output")

FONTS = (
    (str(HERE.parent / "assets/fonts/Anta-Regular.ttf"), 0),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 1),
    ("/System/Library/Fonts/HelveticaNeue.ttc", 1),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
)


def _configure(canvas: int) -> None:
    """Rescale the design, which is authored at 128px, onto the requested square."""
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


def _fit_font(draw: ImageDraw.ImageDraw, text: str, max_w: int, max_h: int, face: tuple[str, int]) -> ImageFont.FreeTypeFont:
    size = max_h
    while size > 8:
        font = ImageFont.truetype(face[0], size, index=face[1])
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        if right - left <= max_w and bottom - top <= max_h:
            return font
        size -= max(1, size // 16)
    return ImageFont.truetype(face[0], 8, index=face[1])


def _body(fill: tuple[int, int, int, int], texture: Image.Image | None) -> Image.Image:
    size = (CARD[0] * SS, CARD[1] * SS)
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(
        (0, 0, size[0] - 1, size[1] - 1),
        radius=_px(RADIUS),
        fill=fill,
        outline=RIM,
        width=SS,
    )

    mask = _shape_mask(size)
    if texture is not None:
        overlay = texture.resize(size, Image.Resampling.LANCZOS).convert("RGBA")
        overlay.putalpha(ImageChops.multiply(overlay.getchannel("A"), Image.new("L", size, TEXTURE_ALPHA)))
        layer.alpha_composite(_masked(overlay, mask))
    layer.alpha_composite(_masked(_grain(size), mask))
    return layer


def _keyline(size: tuple[int, int], width: int) -> Image.Image:
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    inset = _px(9)
    ImageDraw.Draw(layer).rounded_rectangle(
        (inset, inset, size[0] - 1 - inset, size[1] - 1 - inset),
        radius=max(1, _px(RADIUS) - inset),
        outline=(*PINK, 255),
        width=width,
    )
    return layer


def _face_card(rank: str, font_face: tuple[str, int], texture: Image.Image | None) -> Image.Image:
    card = _body(FACE_FILL, texture)
    card.alpha_composite(_keyline(card.size, SS))

    draw = ImageDraw.Draw(card)
    width, height = card.size
    font = _fit_font(draw, rank, int(width * 0.80), int(height * 0.66), font_face)
    draw.text((width / 2, height / 2), rank, font=font, fill=FACE_INK, anchor="mm")
    return card


def _back_motif(kind: str, size: tuple[int, int], font_face: tuple[str, int]) -> Image.Image:
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    width, height = size

    if kind == "s":
        font = _fit_font(draw, "S", int(width * 0.82), int(height * 0.86), font_face)
        draw.text((width / 2, height / 2), "S", font=font, fill=(*PINK, 46), anchor="mm")
    elif kind == "lattice":
        step = _px(9)
        for x in range(-height, width + height, step):
            draw.line((x, 0, x + height, height), fill=(*PINK, 34), width=SS)
            draw.line((x, height, x + height, 0), fill=(*PINK, 34), width=SS)
    else:
        cx, cy = width / 2, height / 2
        for index, radius in enumerate(range(_px(8), int(height * 0.95), _px(7))):
            alpha = max(10, 58 - index * 5)
            draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=(*PINK, alpha), width=SS)

    shape = _shape_mask(size, _px(9) + SS * 3)
    return _masked(layer, shape)


def _back_card(kind: str, font_face: tuple[str, int], texture: Image.Image | None) -> Image.Image:
    card = _body(BACK_FILL, texture)
    card.alpha_composite(_back_motif(kind, card.size, font_face))
    card.alpha_composite(_keyline(card.size, SS * 2))
    return card


def _ease_out(t: float) -> float:
    """The card fills the canvas, so there is no room to overshoot; the settle
    has to come from deceleration alone."""
    return 1.0 - (1.0 - t) ** 3


def _count(ms: int, fps: int, minimum: int = 1) -> int:
    """Frames for a phase at this rate; duration is fixed, so fps only adds frames."""
    return max(minimum, round(ms * fps / 1000))


def _phase_counts(fps: int) -> tuple[int, int, int, int]:
    """Split the fixed timeline into frames, then give the leftover to the hold.

    Rounding each phase independently drifts the total at low rates, and the
    flip needs at least three frames to show a squash.
    """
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
        image = card.resize((max(2, round(card.width * scale_x)), max(2, round(card.height * scale_y))), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (CANVAS * SS, CANVAS * SS), (0, 0, 0, 0))
    x = (canvas.width - image.width) // 2
    y = round((canvas.height - image.height) / 2 + dy * SS)
    canvas.alpha_composite(image, (x, y))
    return canvas.resize((CANVAS, CANVAS), Image.Resampling.LANCZOS)


def _flip_frames(back: Image.Image, face: Image.Image, count: int) -> list[Image.Image]:
    """Squash the card through edge-on; the face takes over past the midpoint.

    Sampling each frame's midpoint rather than its edge keeps every frame
    visibly narrower than the resting card, so none of them collapse into a
    duplicate of the beat frame.
    """
    total = max(3, count)
    frames = []
    for index in range(total):
        progress = (index + 0.5) / total
        width = max(0.06, abs(math.cos(math.pi * progress)))
        frames.append(_frame(back if progress < 0.5 else face, 0.0, width, 1.0))
    return frames


def _face_frames(back: Image.Image, face: Image.Image, fps: int) -> list[Image.Image]:
    rise, beat, flip, hold = _phase_counts(fps)
    frames = [_frame(back, dy) for dy in _rise_offsets(rise)]
    frames += [_frame(back, 0.0) for _ in range(beat)]
    frames += _flip_frames(back, face, flip)
    frames += [_frame(face, 0.0) for _ in range(hold)]
    return frames


def _back_frames(back: Image.Image, fps: int) -> list[Image.Image]:
    rise, beat, flip, hold = _phase_counts(fps)
    frames = [_frame(back, dy) for dy in _rise_offsets(rise)]
    frames += [_frame(back, 0.0) for _ in range(beat)]
    frames += [_frame(back, 0.0) for _ in range(flip + hold)]
    return frames


SENTINEL = (0, 255, 0)  # nothing in the card art is green


def _global_palette(frames: list[Image.Image]) -> Image.Image:
    """One palette for every frame, with index 255 reserved for transparency.

    Per-frame palettes make Pillow re-quantise on save, which reassigns the
    transparency index and can punch holes in the card.
    """
    montage = Image.new("RGB", (CANVAS * 2, CANVAS))
    montage.paste(frames[0].convert("RGB"), (0, 0))
    montage.paste(frames[-1].convert("RGB"), (CANVAS, 0))
    colours = montage.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).getpalette("RGB")

    palette = Image.new("P", (1, 1))
    palette.putpalette([*colours[: 255 * 3], *SENTINEL])
    return palette


def _gif_frame(frame: Image.Image, palette: Image.Image) -> Image.Image:
    alpha = frame.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
    flat = frame.convert("RGB").quantize(palette=palette, dither=Image.Dither.NONE)
    flat.paste(255, mask=alpha.point(lambda a: 255 if a == 0 else 0))
    return flat


def _verify(path: Path) -> None:
    """Catch the two regressions that are invisible in a size report: a remapped
    transparency index (card goes blank) and a wrong canvas."""
    with Image.open(path) as gif:
        if gif.size != (CANVAS, CANVAS):
            raise SystemExit(f"{path.name}: expected {CANVAS}x{CANVAS}, got {gif.size}")
        gif.seek(gif.n_frames - 1)
        alpha = gif.convert("RGBA").getchannel("A")
        if alpha.getbbox() is None:
            raise SystemExit(f"{path.name}: last frame is fully transparent")
        if alpha.getextrema() == (255, 255):
            raise SystemExit(f"{path.name}: no transparency survived encoding")


def _save_gif(frames: list[Image.Image], path: Path, fps: int, loop: int) -> int:
    palette = _global_palette(frames)
    paletted = [_gif_frame(frame, palette) for frame in frames]
    save_kwargs: dict[str, object] = {
        "save_all": True,
        "append_images": paletted[1:],
        "duration": round(1000 / fps),
        "transparency": 255,
        "disposal": 2,
        "optimize": True,
    }
    # No Netscape block at all means "play once and hold" to compliant viewers.
    if loop >= 0:
        save_kwargs["loop"] = loop

    paletted[0].save(path, **save_kwargs)
    _verify(path)
    return path.stat().st_size


def _save_png(frame: Image.Image, path: Path) -> int:
    frame.save(path, optimize=True)
    return path.stat().st_size


def _pick_font() -> tuple[str, int]:
    for face in FONTS:
        if Path(face[0]).is_file():
            return face
    raise SystemExit("No usable bold font found; pass --font /path/to/font.ttf")


def _sheet(tiles: list[tuple[str, Image.Image]], path: Path, font_face: tuple[str, int]) -> None:
    columns = 4
    cell_w, cell_h = CANVAS + round(32 * SCALE), CANVAS + round(42 * SCALE)
    rows = math.ceil(len(tiles) / columns)
    sheet = Image.new("RGB", (columns * cell_w, rows * cell_h), (28, 26, 34))
    draw = ImageDraw.Draw(sheet)
    label_font = _fit_font(draw, "10", round(96 * SCALE), max(8, round(18 * SCALE)), font_face)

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

    wanted = [token.strip() for token in args.only.split(",")] if args.only else [*RANKS, "back"]
    faces = [token for token in wanted if token in RANKS]
    wants_back = "back" in wanted
    unknown = [token for token in wanted if token not in RANKS and token != "back"]
    if unknown:
        raise SystemExit(f"Unknown card: {', '.join(unknown)}")

    back_kind = DEFAULT_BACK
    back = _back_card(back_kind, font_face, texture)
    sizes: list[tuple[str, int]] = []
    tiles: list[tuple[str, Image.Image]] = []

    for rank in faces:
        frames = _face_frames(back, _face_card(rank, font_face, texture), args.fps)
        path = out / f"card_{rank}.gif"
        sizes.append((path.name, _save_gif(frames, path, args.fps, args.loop)))
        static = out / f"card_{rank}_static.png"
        sizes.append((static.name, _save_png(frames[-1], static)))
        tiles.append((rank, frames[-1]))

    if wants_back:
        for kind in BACKS:
            frames = _back_frames(_back_card(kind, font_face, texture), args.fps)
            gif_path = out / f"card_back_{kind}.gif"
            png_path = out / f"card_back_{kind}_static.png"
            sizes.append((gif_path.name, _save_gif(frames, gif_path, args.fps, args.loop)))
            sizes.append((png_path.name, _save_png(frames[-1], png_path)))
            tiles.append((f"back {kind}", frames[-1]))

    if args.sheet and tiles:
        sheet_path = out / "cards_sheet.png"
        _sheet(tiles, sheet_path, font_face)
        sizes.append((sheet_path.name, sheet_path.stat().st_size))

    print(f"\n{out}")
    width = max(len(name) for name, _ in sizes)
    over = False
    for name, size in sizes:
        flag = ""
        if name.endswith(".gif") and size > EMOJI_LIMIT:
            flag = "  OVER 256 KB"
            over = True
        print(f"  {name:<{width}}  {_human(size):>9}{flag}")

    if over:
        print("\nAt least one GIF is too big for a Discord emoji; lower --fps or drop the grain.")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=DEFAULT_OUT, help="output directory")
    parser.add_argument("--only", default="", help="comma list of ranks plus 'back', e.g. A,K,back")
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
