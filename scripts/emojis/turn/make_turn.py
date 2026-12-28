"""Build the Songbird turn emoji: a pink arrow that swings left to right and back.

A transparent animated GIF at 128px. The arrow slides on a smooth sine path so
the turn-around at each end is soft, then loops forever. A dark keyline keeps
it legible on Discord's light theme, and the pink gradient matches the cards.

    uv run scripts/emojis/turn/make_turn.py
    uv run scripts/emojis/turn/make_turn.py --fps 16 --size 96

GIF transparency is one bit, so there is no outer glow; the sheen stays inside
the silhouette.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import EMOJI_LIMIT, save_gif

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = str(HERE / "output")

CANVAS = 128
SS = 4  # supersample factor, shrinks as the canvas grows
WORKING = 512  # supersampled frame budget

PINK = (237, 30, 121)
PINK_BRIGHT = (255, 120, 180)
PINK_PALE = (255, 214, 232)
PINK_DEEP = (176, 18, 88)
CHARCOAL = (20, 16, 24)
KEYLINE = (10, 9, 13)

FRAMES = 16
SWING = 21.0  # design px of travel either side of centre, nearly edge to edge

# Design-pixel arrow at 128px, pointing right and centred on x=64.
ARROW = (
    (24, 50),
    (62, 50),
    (62, 34),
    (104, 64),
    (62, 94),
    (62, 78),
    (24, 78),
)
KEYLINE_WIDTH = 4.5


def _configure(canvas: int) -> None:
    global CANVAS, SS
    CANVAS = canvas
    SS = max(1, round(WORKING / canvas))


def _px(value: float) -> int:
    """Design px (at 128px) to supersampled working px."""
    return max(1, round(value * CANVAS / 128 * SS))


def _arrow_points(dx: float) -> list[tuple[float, float]]:
    cx, cy = CANVAS * SS / 2, CANVAS * SS / 2
    scale = CANVAS / 128 * SS
    return [(cx + (x - 64) * scale + dx * scale, cy + (y - 64) * scale) for x, y in ARROW]


def _arrow_sprite() -> Image.Image:
    """One centred arrow at working resolution, pink gradient and keyline."""
    size = (CANVAS * SS, CANVAS * SS)
    points = _arrow_points(0.0)

    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon(points, fill=255)

    gradient = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(gradient)
    top = _px(30)
    bottom = _px(98)
    for y in range(top, bottom):
        t = (y - top) / max(1, bottom - top)
        colour = _mix(PINK_BRIGHT, PINK, t / 0.55) if t < 0.55 else _mix(PINK, PINK_DEEP, (t - 0.55) / 0.45)
        draw.line((0, y, size[0], y), fill=(*colour, 255))

    sprite = Image.new("RGBA", size, (0, 0, 0, 0))
    sprite.alpha_composite(Image.composite(gradient, Image.new("RGBA", size, (0, 0, 0, 0)), mask))

    # Inner sheen along the upper shaft and the top edge of the head.
    sheen = Image.new("RGBA", size, (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(sheen)
    sdraw.line(
        [(32, 56), (61, 56)],
        fill=(*PINK_PALE, 220),
        width=_px(3.2),
    )
    sdraw.line(
        [(68, 42), (95, 63)],
        fill=(*PINK_PALE, 190),
        width=_px(3.2),
    )
    sheen.putalpha(ImageChops.multiply(sheen.getchannel("A"), mask))
    sprite.alpha_composite(sheen)

    line = [*points, points[0]]
    ImageDraw.Draw(sprite).line(line, fill=(*KEYLINE, 255), width=_px(KEYLINE_WIDTH), joint="curve")
    return sprite


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t), round(a[2] + (b[2] - a[2]) * t)


def _frame(sprite: Image.Image, index: int) -> Image.Image:
    # sin gives a smooth ping-pong: centre at frame 0, extremes at frames 4 and 12.
    dx = -SWING * math.sin(2 * math.pi * index / FRAMES)
    canvas = Image.new("RGBA", sprite.size, (0, 0, 0, 0))
    canvas.alpha_composite(sprite, (round(dx * CANVAS / 128 * SS), 0))
    return canvas.resize((CANVAS, CANVAS), Image.Resampling.LANCZOS)


def _build_frames() -> list[Image.Image]:
    sprite = _arrow_sprite()
    return [_frame(sprite, index) for index in range(FRAMES)]


def _sheet(frames: list[Image.Image], path: Path) -> None:
    columns = 4
    cell = CANVAS + 16
    rows = math.ceil(len(frames) / columns)
    sheet = Image.new("RGB", (columns * cell, rows * cell), (33, 31, 38))
    draw = ImageDraw.Draw(sheet)
    for index, frame in enumerate(frames):
        column, row = index % columns, index // columns
        x, y = column * cell + 8, row * cell + 8
        sheet.paste(frame, (x, y), frame)
        draw.text((x + 2, y + 2), str(index), fill=(190, 184, 200))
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

    frames = _build_frames()
    gif_path = out / "turn_arrow.gif"
    gif_size = save_gif(frames, gif_path, args.fps, args.loop, CANVAS, palette_samples=frames, palette_columns=4)
    sheet_path = out / "turn_arrow_sheet.png"
    _sheet(frames, sheet_path)

    sizes = [
        (gif_path.name, gif_size),
        (sheet_path.name, sheet_path.stat().st_size),
    ]
    print(f"\n{out}")
    width = max(len(name) for name, _ in sizes)
    for name, size in sizes:
        flag = "  OVER 256 KB" if name.endswith(".gif") and size > EMOJI_LIMIT else ""
        print(f"  {name:<{width}}  {_human(size):>9}{flag}")
    if gif_size > EMOJI_LIMIT:
        print("\nThe GIF is too big for a Discord emoji; lower --fps or --size.")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=DEFAULT_OUT, help="output directory")
    parser.add_argument("--size", type=int, default=128, help="square canvas in px")
    parser.add_argument("--fps", type=int, default=12, help="frame rate; only changes frame duration of the fixed loop")
    parser.add_argument("--loop", type=int, default=0, help="Netscape repeat count: 0 loops forever, -1 plays once")
    return _build(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
