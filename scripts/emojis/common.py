"""Shared pieces for the emoji generators: GIF encoding, palette, and checks."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

EMOJI_LIMIT = 256 * 1024
SENTINEL = (0, 255, 0)  # nothing in the art is green


def fit_font(draw: ImageDraw.ImageDraw, text: str, max_w: int, max_h: int, face: tuple[str, int]) -> ImageFont.FreeTypeFont:
    size = max_h
    while size > 8:
        font = ImageFont.truetype(face[0], size, index=face[1])
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        if right - left <= max_w and bottom - top <= max_h:
            return font
        size -= max(1, size // 16)
    return ImageFont.truetype(face[0], 8, index=face[1])


def global_palette(samples: list[Image.Image], canvas: int, columns: int = 2) -> Image.Image:
    """One palette for every frame, with index 255 reserved for transparency.

    Per-frame palettes make Pillow re-quantise on save, which reassigns the
    transparency index and can punch holes in the art.
    """
    rows = (len(samples) + columns - 1) // columns
    montage = Image.new("RGB", (canvas * columns, canvas * rows))
    for index, sample in enumerate(samples):
        montage.paste(sample.convert("RGB"), ((index % columns) * canvas, (index // columns) * canvas))
    colours = montage.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).getpalette("RGB")

    palette = Image.new("P", (1, 1))
    palette.putpalette([*colours[: 255 * 3], *SENTINEL])
    return palette


def gif_frame(frame: Image.Image, palette: Image.Image) -> Image.Image:
    alpha = frame.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
    flat = frame.convert("RGB").quantize(palette=palette, dither=Image.Dither.NONE)
    flat.paste(255, mask=alpha.point(lambda a: 255 if a == 0 else 0))
    return flat


def verify_gif(path: Path, canvas: int) -> None:
    """Catch the two regressions that are invisible in a size report: a remapped
    transparency index (art goes blank) and a wrong canvas."""
    with Image.open(path) as gif:
        if gif.size != (canvas, canvas):
            raise SystemExit(f"{path.name}: expected {canvas}x{canvas}, got {gif.size}")
        gif.seek(gif.n_frames - 1)
        alpha = gif.convert("RGBA").getchannel("A")
        if alpha.getbbox() is None:
            raise SystemExit(f"{path.name}: last frame is fully transparent")
        if alpha.getextrema() == (255, 255):
            raise SystemExit(f"{path.name}: no transparency survived encoding")


def save_gif(
    frames: list[Image.Image],
    path: Path,
    fps: int,
    loop: int,
    canvas: int,
    palette_samples: list[Image.Image] | None = None,
    palette_columns: int = 2,
) -> int:
    palette = global_palette(palette_samples or [frames[0], frames[-1]], canvas, palette_columns)
    paletted = [gif_frame(frame, palette) for frame in frames]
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
    verify_gif(path, canvas)
    return path.stat().st_size
