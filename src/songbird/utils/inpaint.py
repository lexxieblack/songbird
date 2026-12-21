"""Reconstruct the background behind OCR glyphs before drawing translations."""

from __future__ import annotations

from collections.abc import Sequence

import cv2
import numpy as np
from numpy import typing as npt
from PIL import Image

from songbird.models.ocr import TextLine
from songbird.utils import text_style

INPAINT_RADIUS_MIN = 2.0
INPAINT_RADIUS_MAX = 6.0


def erase(image: Image.Image, lines: Sequence[TextLine]) -> Image.Image:
    """Return an RGBA copy of the image with each line's glyphs reconstructed in place."""
    canvas = np.array(image.convert("RGBA"), dtype=np.uint8)
    source = image.convert("RGB")
    for line in lines:
        _erase_line(canvas, source, line)
    return Image.fromarray(canvas, mode="RGBA")


def _erase_line(canvas: npt.NDArray[np.uint8], source: Image.Image, line: TextLine) -> None:
    style = line.style
    sample = text_style.sample_glyphs(source, line.box, allowed_box=line.erase_box)
    if not sample.ink.any():
        return
    extra = 2 if style.stroke_width > 0 or style.shadow else 1
    cover = text_style.dilate_mask(sample.ink, extra)
    mask = cover.astype(np.uint8) * 255

    if style.background_kind == "textured":
        radius = max(INPAINT_RADIUS_MIN, min(INPAINT_RADIUS_MAX, line.box.height * 0.15))
        try:
            fill = cv2.inpaint(sample.rgb, mask, radius, cv2.INPAINT_TELEA).astype(np.float32)
        except cv2.error:
            fill = _flat_fill(sample, style.background_color)
    elif style.background_kind == "gradient":
        fill = np.clip(sample.background, 0, 255).astype(np.float32)
    else:
        fill = _flat_fill(sample, style.background_color)

    alpha = cover.astype(np.float32)
    blurred = cv2.GaussianBlur(alpha, (3, 3), 0)
    blend_alpha = np.maximum(blurred, alpha)[..., None]

    region = canvas[sample.y : sample.y + sample.rgb.shape[0], sample.x : sample.x + sample.rgb.shape[1], :3]
    blended = region.astype(np.float32) * (1.0 - blend_alpha) + fill * blend_alpha
    region[:] = np.clip(np.rint(blended), 0, 255).astype(np.uint8)


def _flat_fill(sample: text_style.GlyphSample, color: tuple[int, int, int]) -> npt.NDArray[np.float32]:
    return np.broadcast_to(np.array(color, dtype=np.float32), sample.rgb.shape).copy()
