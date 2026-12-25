"""Build the Songbird heart emoji: a transparent animated GIF at 128px.

The glitch heart beats a lub-dub on charcoal with scrolling scanlines, a
wobbling chromatic ghost, displaced slices, and a ring-free burst of sparks
peeling off the silhouette on each thump.

    uv run scripts/emojis/heart/make_heart.py
    uv run scripts/emojis/heart/make_heart.py --fps 16 --size 96

GIF transparency is one bit, so the glow stays inside the silhouette, like the
card emojis.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import EMOJI_LIMIT, save_gif

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = str(HERE / "output")

CANVAS = 128
SS = 4  # supersample factor, shrinks as the canvas grows
WORKING = 512  # supersampled frame budget

PINK = (237, 30, 121)
PINK_BRIGHT = (255, 120, 180)
PINK_PALE = (255, 214, 232)
CHARCOAL = (20, 16, 24)
GRAIN_ALPHA = 10

HEART_WIDTH = 84  # design px at 128, leaves room for the beat scale-up

# 16 frames per loop: quick lub, short dip, softer dub, settle.
BEAT = (1.0, 1.02, 1.05, 1.08, 1.10, 1.09, 1.05, 1.02, 1.01, 1.04, 1.06, 1.07, 1.06, 1.04, 1.02, 1.005)
PEAK_INDEX = 4
SECOND_PEAK_INDEX = 11

_GRAIN: Image.Image | None = None


def _configure(canvas: int) -> None:
    global CANVAS, SS, _GRAIN
    CANVAS = canvas
    SS = max(1, round(WORKING / canvas))
    _GRAIN = None


def _px(value: float) -> int:
    """Design px (at 128px) to supersampled working px."""
    return max(1, round(value * CANVAS / 128 * SS))


def _beat_pulse(index: int) -> float:
    low, high = min(BEAT), max(BEAT)
    return (BEAT[index] - low) / (high - low)


def _raw_heart(steps: int = 360) -> list[tuple[float, float]]:
    points = []
    for index in range(steps):
        t = 2 * math.pi * index / steps
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        points.append((x, y))
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    width = max(xs) - min(xs)
    return [((x - cx) / width, (y - cy) / width) for x, y in points]


_RAW = _raw_heart()
RAW_ASPECT = max(y for _, y in _RAW) - min(y for _, y in _RAW)
_BOUNDARY = sorted((math.atan2(y, x), math.hypot(x, y)) for x, y in _RAW)


def _boundary_radius(angle: float, width: float) -> float:
    """Heart outline radius along a ray from the centre, in working px."""
    lo, hi = 0, len(_BOUNDARY)
    while lo < hi:
        mid = (lo + hi) // 2
        if _BOUNDARY[mid][0] < angle:
            lo = mid + 1
        else:
            hi = mid
    index = lo % len(_BOUNDARY)
    return _BOUNDARY[index][1] * width


def _heart_points(width: float, center: tuple[float, float]) -> list[tuple[float, float]]:
    cx, cy = center
    return [(cx + x * width, cy + y * width) for x, y in _RAW]


def _mask(points: list[tuple[float, float]]) -> Image.Image:
    mask = Image.new("L", (CANVAS * SS, CANVAS * SS), 0)
    ImageDraw.Draw(mask).polygon(points, fill=255)
    return mask


def _grain(size: tuple[int, int]) -> Image.Image:
    global _GRAIN
    if _GRAIN is None or _GRAIN.size != size:
        noise = Image.effect_noise(size, 18)
        alpha = Image.new("L", size, GRAIN_ALPHA)
        _GRAIN = Image.merge("RGBA", (noise, noise, noise, alpha))
    return _GRAIN


def _masked(layer: Image.Image, mask: Image.Image) -> Image.Image:
    out = layer.copy()
    out.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    return out


def _open_line(draw: ImageDraw.ImageDraw, points: list[tuple[float, float]], fill: tuple[int, ...], width: int) -> None:
    draw.line([*points, points[0]], fill=fill, width=width, joint="curve")


def _charcoal_card(points: list[tuple[float, float]], mask: Image.Image) -> Image.Image:
    size = (CANVAS * SS, CANVAS * SS)
    card = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(card).polygon(points, fill=(*CHARCOAL, 255))
    card.alpha_composite(_masked(_grain(size), mask))
    return card


def _add_rim(card: Image.Image, mask: Image.Image, points: list[tuple[float, float]], pulse: float) -> None:
    size = card.size
    glow = Image.new("RGBA", size, (0, 0, 0, 0))
    _open_line(ImageDraw.Draw(glow), points, (*PINK, 255), _px(2.6 * 4))
    glow = glow.filter(ImageFilter.GaussianBlur(_px(5.5)))
    glow.putalpha(glow.getchannel("A").point(lambda a: round(a * (0.45 + 0.55 * pulse) * 0.9)))
    card.alpha_composite(_masked(glow, mask))

    rim = Image.new("RGBA", size, (0, 0, 0, 0))
    _open_line(ImageDraw.Draw(rim), points, (*PINK, 255), _px(2.6))
    card.alpha_composite(rim)


def _glitch_frame(index: int, total: int, center: tuple[float, float]) -> Image.Image:
    pulse = _beat_pulse(index)
    t = index / total
    width = _px(HEART_WIDTH) * BEAT[index]
    points = _heart_points(width, center)
    mask = _mask(points)
    size = (CANVAS * SS, CANVAS * SS)
    card = _charcoal_card(points, mask)

    # Scrolling scanlines inside the silhouette.
    scan = Image.new("RGBA", size, (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(scan)
    step = _px(4)
    offset = round((index * _px(1.5)) % step)
    for y in range(offset, size[1], step):
        sdraw.line((0, y, size[0], y), fill=(*PINK, 48), width=max(1, _px(0.8)))
    card.alpha_composite(_masked(scan, mask))
    _add_rim(card, mask, points, pulse)

    amp = _px(0.7 + 2.4 * pulse)
    edges = (0.24, 0.34, 0.42, 0.52, 0.60, 0.72, 0.80, 0.88)
    bounds = [0, *(round(frac * size[1]) for frac in edges), size[1]]

    out = Image.new("RGBA", size, (0, 0, 0, 0))
    ghost = Image.new("RGBA", size, (*PINK, 0))
    ghost.putalpha(card.getchannel("A").point(lambda a: round(a * 0.58)))
    ghost_dx = -round(_px(1.0 + 1.8 * pulse) * (0.75 + 0.25 * math.sin(2 * math.pi * 2 * t)))
    out.alpha_composite(ghost, (ghost_dx, 0))

    for band, (top, bottom) in enumerate(zip(bounds, bounds[1:], strict=False)):
        wave = math.sin(index * 1.7 + band * 2.1)
        shift = round(wave * amp * (1.0 if band % 2 else 0.5))
        if pulse > 0.8 and band in (3, 5):
            shift += round(amp * 0.55)
        if pulse > 0.95 and band == 2:
            shift += round(amp * 0.8)
        strip = card.crop((0, top, size[0], bottom))
        out.alpha_composite(strip, (shift, top))

    if pulse > 0.7:
        bars = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(bars)
        bar_specs = ((edges[2], 0.42, 1.8), (edges[4], 0.30, 1.2))
        if pulse > 0.95:
            bar_specs += ((edges[5], 0.22, 1.2),)
        for frac, length, thickness in bar_specs:
            y = round(frac * size[1]) + round(amp * 0.4)
            start = round(size[0] * 0.26)
            draw.rectangle((start, y, start + round(size[0] * length), y + _px(thickness)), fill=(*PINK_BRIGHT, 230))
        out.alpha_composite(_masked(bars, mask))
    return out


def _beat_fx(card: Image.Image, index: int, total: int, center: tuple[float, float], width: float) -> None:
    """Sparks peel off the heart outline on each thump, shrinking as they go."""
    layer = Image.new("RGBA", card.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cx, cy = center
    events = ((PEAK_INDEX, 1.0), (SECOND_PEAK_INDEX, 0.75))

    for peak_index, strength in events:
        age = (index - peak_index) % total
        life = 6 if strength >= 1 else 5
        if age >= life:
            continue
        frac = age / (life - 1)
        count = 7 if strength >= 1 else 5
        limit = _px(59)
        for spark in range(count):
            seed = peak_index * 17 + spark * 31
            angle = (spark / count) * 2 * math.pi + 0.4 + (seed % 7) * 0.11
            boundary = _boundary_radius(angle, width) + _px(0.6)
            speed = 0.65 + 0.35 * ((seed * 13) % 10) / 9
            distance = min(limit, boundary + _px(18) * speed * frac)
            x = cx + math.cos(angle) * distance
            y = cy + math.sin(angle) * distance
            dot_r = _px(1.7 * (1.0 - 0.55 * frac) * (1.0 if strength >= 1 else 0.8))
            color = PINK_PALE if strength >= 1 and age < 2 else PINK_BRIGHT
            draw.ellipse((x - dot_r, y - dot_r, x + dot_r, y + dot_r), fill=(*color, 255))

    card.alpha_composite(layer)


def _build_frames() -> tuple[list[Image.Image], Image.Image]:
    total = len(BEAT)
    center = (CANVAS * SS / 2, CANVAS * SS / 2 + _px(1))
    frames: list[Image.Image] = []
    for index in range(total):
        work = _glitch_frame(index, total, center)
        width = _px(HEART_WIDTH) * BEAT[index]
        _beat_fx(work, index, total, center, width)
        frames.append(work.resize((CANVAS, CANVAS), Image.Resampling.LANCZOS))
    return frames, frames[PEAK_INDEX]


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

    frames, peak_frame = _build_frames()
    gif_path = out / "heart.gif"
    gif_size = save_gif(frames, gif_path, args.fps, args.loop, CANVAS, palette_samples=frames, palette_columns=4)
    png_path = out / "heart_static.png"
    frames[0].save(png_path, optimize=True)
    sheet_path = out / "heart_sheet.png"
    sheet = Image.new("RGB", (CANVAS, CANVAS), (20, 18, 25))
    sheet.paste(peak_frame, (0, 0), peak_frame)
    sheet.save(sheet_path, optimize=True)

    sizes = [
        (gif_path.name, gif_size),
        (png_path.name, png_path.stat().st_size),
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
