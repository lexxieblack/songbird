"""Estimate text color, background, weight, slant, and outline from image pixels."""

from __future__ import annotations

import math
from typing import Literal, NamedTuple

import cv2
import numpy as np
from numpy import typing as npt
from PIL import Image

from songbird.models.ocr import Box, Color, TextLine, TextStyle

MIN_CONTRAST = 16.0
FLAT_STDDEV = 8.0
GRADIENT_RANGE = 8.0
TEXTURED_STDDEV = 12.0
ROTATION_EPSILON = math.radians(3.0)
DESKEW_EPSILON = math.radians(2.5)
ROTATION_LIMIT = math.radians(20.0)
BOLD_STROKE_RATIO = 0.16
ITALIC_SLOPE = -0.12
STROKE_RESIDUAL = 24.0

BackgroundKind = Literal["flat", "gradient", "textured"]
GradientDirection = Literal["vertical", "horizontal"]


class GlyphSample(NamedTuple):
    """Pixel data around one OCR line, in ROI coordinates."""

    x: int
    y: int
    rgb: npt.NDArray[np.uint8]
    ink: npt.NDArray[np.bool_]
    background: npt.NDArray[np.float32]
    flat_color: Color
    background_kind: BackgroundKind
    background_start: Color
    background_end: Color
    gradient_direction: GradientDirection | None


def measure_line_angle(image: Image.Image, box: Box) -> float | None:
    """Measure a line's tilt for page deskew, ignoring near-horizontal noise."""
    sample = sample_glyphs(image, box)
    return _estimate_angle(sample, box, epsilon=DESKEW_EPSILON)


def analyze_line(image: Image.Image, line: TextLine) -> TextStyle:
    """Estimate a line's rendering style, refining its box rotation when confident."""
    sample = sample_glyphs(image, line.box)
    angle = _estimate_angle(sample, line.box)
    if angle is not None:
        line.box = _oriented_box(sample, angle)
        sample = sample_glyphs(image, line.box)
    style = _build_style(sample, line.box)
    line.style = style
    return style


def sample_glyphs(image: Image.Image, box: Box, *, allowed_box: Box | None = None) -> GlyphSample:
    """Separate glyph pixels from the surrounding background in a padded line crop."""
    coverage = allowed_box or box
    rgb_full = np.asarray(image.convert("RGB"), dtype=np.uint8)
    image_height, image_width = rgb_full.shape[:2]
    x0, y0, x1, y1 = _region_bounds(coverage, image_width, image_height)
    width, height = x1 - x0, y1 - y0
    if width <= 0 or height <= 0:
        return _empty_sample(x0, y0)

    rgb = rgb_full[y0:y1, x0:x1]
    pixels = rgb.astype(np.float32)
    allowed = _polygon_mask(height, width, _expanded_box(coverage, 1.0), x0, y0)
    box_mask = _polygon_mask(height, width, coverage, x0, y0)
    ring_mask = ~box_mask
    if int(ring_mask.sum()) < 8:
        ring_mask = np.ones((height, width), dtype=bool)

    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    xn = (xx - (width - 1) / 2) / max(width, 1)
    yn = (yy - (height - 1) / 2) / max(height, 1)
    design = np.stack([xn, yn, np.ones_like(xn)], axis=-1)

    coeffs = _robust_plane(pixels, design, ring_mask)
    if coeffs is None:
        flat_color = _as_color(np.median(pixels[ring_mask], axis=0))
        background = np.broadcast_to(np.array(flat_color, dtype=np.float32), pixels.shape).copy()
    else:
        background = _predict(design, coeffs)
    distance = np.linalg.norm(pixels - background, axis=2)
    threshold = _otsu_threshold(distance, allowed)
    ink = allowed & (distance > threshold)

    for _ in range(2):
        background_mask = ~dilate_mask(ink, 1)
        if int(background_mask.sum()) < 20:
            break
        refined = _fit_plane(pixels, design, background_mask)
        if refined is None:
            break
        coeffs = refined
        background = _predict(design, coeffs)
        distance = np.linalg.norm(pixels - background, axis=2)
        threshold = _otsu_threshold(distance, allowed)
        updated = allowed & (distance > threshold)
        if np.array_equal(updated, ink):
            ink = updated
            break
        ink = updated

    ink = _drop_specks(ink)
    background_mask = ~dilate_mask(ink, 1)
    if int(background_mask.sum()) < 20:
        background_mask = ring_mask
    refined = _robust_plane(pixels, design, background_mask)
    if refined is not None:
        coeffs = refined
        background = _predict(design, coeffs)

    bg_pixels = pixels[background_mask]
    flat_color = _as_color(np.median(bg_pixels, axis=0))
    if coeffs is not None:
        background = np.clip(background, 0, 255).astype(np.float32)
        residual = pixels - background
        flat_array = np.array(flat_color, dtype=np.float32)
        raw_spread = float(np.median(np.linalg.norm(bg_pixels - flat_array, axis=1)))
        residual_spread = float(np.median(np.linalg.norm(residual[background_mask], axis=1)))
        range_x = float(np.linalg.norm(background[height // 2, -1] - background[height // 2, 0]))
        range_y = float(np.linalg.norm(background[-1, width // 2] - background[0, width // 2]))
    else:
        raw_spread = residual_spread = range_x = range_y = 0.0
        background = np.broadcast_to(np.array(flat_color, dtype=np.float32), pixels.shape).copy()

    if raw_spread < FLAT_STDDEV and max(range_x, range_y) < GRADIENT_RANGE:
        kind: BackgroundKind = "flat"
        direction: GradientDirection | None = None
        start = end = flat_color
        background = np.broadcast_to(np.array(flat_color, dtype=np.float32), pixels.shape).copy()
    elif max(range_x, range_y) >= GRADIENT_RANGE and residual_spread <= max(4.0, raw_spread * 0.4):
        kind = "gradient"
        direction = "horizontal" if range_x >= range_y else "vertical"
        if direction == "horizontal":
            start = _as_color(background[height // 2, 0])
            end = _as_color(background[height // 2, -1])
        else:
            start = _as_color(background[0, width // 2])
            end = _as_color(background[-1, width // 2])
    elif raw_spread < TEXTURED_STDDEV:
        kind = "flat"
        direction = None
        start = end = flat_color
        background = np.broadcast_to(np.array(flat_color, dtype=np.float32), pixels.shape).copy()
    else:
        kind = "textured"
        direction = None
        start = end = flat_color

    return GlyphSample(
        x=x0,
        y=y0,
        rgb=rgb,
        ink=ink,
        background=background.astype(np.float32),
        flat_color=flat_color,
        background_kind=kind,
        background_start=start,
        background_end=end,
        gradient_direction=direction,
    )


def _region_bounds(box: Box, image_width: int, image_height: int) -> tuple[int, int, int, int]:
    left, top, right, bottom = box.aabb()
    pad = int(max(2, min(6, round(max(1.0, box.height) * 0.3))))
    x0 = max(0, math.floor(left) - pad)
    y0 = max(0, math.floor(top) - pad)
    x1 = min(image_width, math.ceil(right) + pad)
    y1 = min(image_height, math.ceil(bottom) + pad)
    return x0, y0, x1, y1


def _expanded_box(box: Box, margin: float) -> Box:
    return Box(
        left=box.left - margin,
        top=box.top - margin,
        right=box.right + margin,
        bottom=box.bottom + margin,
        angle=box.angle,
    )


def _polygon_mask(height: int, width: int, box: Box, x0: int, y0: int) -> npt.NDArray[np.bool_]:
    mask = np.zeros((height, width), dtype=np.uint8)
    corners = np.array(
        [[round(x - x0), round(y - y0)] for x, y in box.corners()],
        dtype=np.int32,
    )
    cv2.fillPoly(mask, [corners], 255)
    return mask.astype(bool)


def _empty_sample(x: int, y: int) -> GlyphSample:
    rgb = np.zeros((1, 1, 3), dtype=np.uint8)
    background = np.full((1, 1, 3), 255.0, dtype=np.float32)
    return GlyphSample(
        x=x,
        y=y,
        rgb=rgb,
        ink=np.zeros((1, 1), dtype=bool),
        background=background,
        flat_color=(255, 255, 255),
        background_kind="flat",
        background_start=(255, 255, 255),
        background_end=(255, 255, 255),
        gradient_direction=None,
    )


def _fit_plane(
    pixels: npt.NDArray[np.float32],
    design: npt.NDArray[np.float32],
    mask: npt.NDArray[np.bool_],
) -> npt.NDArray[np.float32] | None:
    rows = design[mask]
    values = pixels[mask]
    if len(rows) < 4:
        return None
    coeffs, *_ = np.linalg.lstsq(rows, values, rcond=None)
    return np.asarray(coeffs, dtype=np.float32)


def _robust_plane(
    pixels: npt.NDArray[np.float32],
    design: npt.NDArray[np.float32],
    mask: npt.NDArray[np.bool_],
) -> npt.NDArray[np.float32] | None:
    current = mask
    coeffs = _fit_plane(pixels, design, current)
    for _ in range(2):
        if coeffs is None or int(current.sum()) < 8:
            break
        predicted = _predict(design, coeffs)
        residuals = np.linalg.norm(pixels - predicted, axis=2)
        ring_residuals = residuals[current]
        median = float(np.median(ring_residuals))
        keep = current & (residuals <= max(median * 2.5, median + 10.0))
        if int(keep.sum()) < max(8, int(0.25 * current.sum())) or int(keep.sum()) == int(current.sum()):
            break
        current = keep
        coeffs = _fit_plane(pixels, design, current)
    return coeffs


def _predict(design: npt.NDArray[np.float32], coeffs: npt.NDArray[np.float32]) -> npt.NDArray[np.float32]:
    return np.asarray(np.einsum("hwc,cd->hwd", design, coeffs, optimize=True), dtype=np.float32)


def _otsu_threshold(distance: npt.NDArray[np.float32], allowed: npt.NDArray[np.bool_]) -> float:
    values = np.where(allowed, np.clip(distance, 0, 255), 0).astype(np.uint8)
    if int(values.max()) < 5:
        return 256.0
    threshold, _ = cv2.threshold(values, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    return max(float(threshold), MIN_CONTRAST)


def dilate_mask(mask: npt.NDArray[np.bool_], iterations: int) -> npt.NDArray[np.bool_]:
    kernel = np.ones((3, 3), dtype=np.uint8)
    return np.asarray(cv2.dilate(mask.astype(np.uint8), kernel, iterations=iterations), dtype=bool)


def _drop_specks(mask: npt.NDArray[np.bool_]) -> npt.NDArray[np.bool_]:
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    if count <= 1:
        return mask
    areas = stats[:, cv2.CC_STAT_AREA]
    keep = areas >= 2
    keep[0] = False
    return np.asarray(keep[labels], dtype=bool)


def _as_color(values: npt.NDArray[np.floating]) -> Color:
    red, green, blue = (max(0, min(255, round(float(value)))) for value in values[:3])
    return (red, green, blue)


def _estimate_angle(sample: GlyphSample, box: Box, *, epsilon: float = ROTATION_EPSILON) -> float | None:
    ink = sample.ink
    if int(ink.sum()) < 24 or box.width < max(12.0, box.height * 1.5) or box.height < 5:
        return None
    ys, xs = np.nonzero(ink)
    points = np.stack([xs + sample.x, ys + sample.y], axis=1).astype(np.float32)
    centered = points - points.mean(axis=0)
    covariance = centered.T @ centered / len(points)
    values, vectors = np.linalg.eigh(covariance)
    if values[-1] <= 0 or values[0] <= 0:
        return None
    if math.sqrt(float(values[-1] / values[0])) < 2.0:
        return None
    angle = math.atan2(float(vectors[1, -1]), float(vectors[0, -1]))
    if angle > math.pi / 2:
        angle -= math.pi
    if angle <= -math.pi / 2:
        angle += math.pi
    if abs(angle) > ROTATION_LIMIT or abs(angle) < epsilon:
        return None
    return angle


def _oriented_box(sample: GlyphSample, angle: float) -> Box:
    ys, xs = np.nonzero(sample.ink)
    points = np.stack([xs + sample.x, ys + sample.y], axis=1).astype(np.float32)
    axis = np.array([math.cos(angle), math.sin(angle)], dtype=np.float32)
    perpendicular = np.array([-math.sin(angle), math.cos(angle)], dtype=np.float32)
    along = points @ axis
    across = points @ perpendicular
    width = float(along.max() - along.min())
    height = float(across.max() - across.min())
    center = axis * float((along.max() + along.min()) / 2) + perpendicular * float((across.max() + across.min()) / 2)
    return Box(
        left=float(center[0] - width / 2),
        top=float(center[1] - height / 2),
        right=float(center[0] + width / 2),
        bottom=float(center[1] + height / 2),
        angle=angle,
    )


def _build_style(sample: GlyphSample, box: Box) -> TextStyle:
    background_color = sample.flat_color if sample.background_kind == "flat" else _background_color(sample)
    ink = sample.ink
    if not ink.any():
        return TextStyle(
            text_color=_contrast_color(sample.flat_color),
            background_kind=sample.background_kind,
            background_color=background_color,
            background_start=sample.background_start,
            background_end=sample.background_end,
            gradient_direction=sample.gradient_direction,
        )

    core_kernel = np.ones((3, 3), dtype=np.uint8)
    core = cv2.erode(ink.astype(np.uint8), core_kernel, iterations=1).astype(bool)
    if int(core.sum()) >= max(4, int(ink.sum() * 0.1)):
        text_color = _as_color(np.median(sample.rgb[core], axis=0))
    else:
        text_color = _as_color(np.median(sample.rgb[ink], axis=0))

    rows = np.nonzero(ink)[0]
    ink_height = int(rows.max() - rows.min() + 1) if len(rows) else 0
    stroke_width, stroke_color, shadow, shadow_color = _detect_outline(sample, text_color)
    return TextStyle(
        text_color=text_color,
        bold=_stroke_ratio(ink) >= BOLD_STROKE_RATIO,
        italic=_slant_slope(ink, box) <= ITALIC_SLOPE,
        font_size=float(ink_height),
        stroke_width=stroke_width,
        stroke_color=stroke_color,
        shadow=shadow,
        shadow_color=shadow_color,
        background_kind=sample.background_kind,
        background_color=background_color,
        background_start=sample.background_start,
        background_end=sample.background_end,
        gradient_direction=sample.gradient_direction,
        reliable=_mask_is_reliable(sample, box),
    )


def _mask_is_reliable(sample: GlyphSample, box: Box) -> bool:
    area = max(1.0, box.width * box.height)
    return float(sample.ink.sum()) / area <= 0.75


def _background_color(sample: GlyphSample) -> Color:
    if sample.background_kind == "gradient":
        color = (np.array(sample.background_start) + np.array(sample.background_end)) / 2
        return _as_color(color)
    return sample.flat_color


def _contrast_color(background: Color) -> Color:
    luminance = 0.2126 * background[0] + 0.7152 * background[1] + 0.0722 * background[2]
    return (17, 17, 17) if luminance > 140 else (245, 245, 245)


def _stroke_ratio(ink: npt.NDArray[np.bool_]) -> float:
    rows = np.nonzero(ink)[0]
    if not len(rows):
        return 0.0
    height = int(rows.max() - rows.min() + 1)
    runs: list[int] = []
    for row in ink:
        changes = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        starts = np.flatnonzero(changes == 1)
        ends = np.flatnonzero(changes == -1)
        runs.extend((ends - starts).tolist())
    if not runs or height <= 0:
        return 0.0
    return float(np.median(runs)) / height


def _slant_slope(ink: npt.NDArray[np.bool_], box: Box) -> float:
    """Find the shear that makes glyph stems vertical; negative means italic."""
    if abs(box.angle) > math.radians(2.0):
        return 0.0
    ys, xs = np.nonzero(ink)
    if len(ys) < 20:
        return 0.0
    relative_y = ys.astype(np.float32) - (ink.shape[0] - 1) / 2

    def score(shear: float) -> float:
        shifted = np.rint(xs.astype(np.float32) + shear * relative_y).astype(np.int64)
        shifted -= int(shifted.min())
        columns = np.bincount(shifted).astype(np.float64)
        return float(np.dot(columns, columns))

    best_shear = 0.0
    best_score = score(0.0)
    for candidate in np.arange(-0.36, 0.3601, 0.04):
        candidate_score = score(float(candidate))
        if candidate_score > best_score:
            best_score, best_shear = candidate_score, float(candidate)
    coarse = best_shear
    for candidate in np.arange(coarse - 0.04, coarse + 0.0401, 0.01):
        candidate_score = score(float(candidate))
        if candidate_score > best_score:
            best_score, best_shear = candidate_score, float(candidate)
    return -best_shear


def _detect_outline(
    sample: GlyphSample,
    text_color: Color,
) -> tuple[float, Color | None, bool, Color | None]:
    if sample.background_kind == "textured":
        return 0.0, None, False, None
    ink = sample.ink
    if int(ink.sum()) < 20:
        return 0.0, None, False, None
    pixels = sample.rgb.astype(np.float32)
    text = np.array(text_color, dtype=np.float32)
    core = ink & (np.linalg.norm(pixels - text, axis=2) <= 60.0)
    if int(core.sum()) < 10:
        return 0.0, None, False, None
    background = sample.background
    nonzero = np.linalg.norm(pixels - background, axis=2) > 10.0
    ring = dilate_mask(core, 2) & ~core & nonzero
    if int(ring.sum()) < 12:
        return 0.0, None, False, None

    direction = text - background
    denominator = np.sum(direction * direction, axis=2)
    denominator = np.where(denominator < 1.0, 1.0, denominator)
    projection = np.clip(np.sum((pixels - background) * direction, axis=2) / denominator, 0.0, 1.0)
    closest = background + projection[..., None] * direction
    residual = np.linalg.norm(pixels - closest, axis=2)

    right_below = np.roll(core, 1, axis=1) | np.roll(core, 1, axis=0)
    left_above = np.roll(core, -1, axis=1) | np.roll(core, -1, axis=0)
    lower = ring & right_below & ~left_above
    upper = ring & left_above & ~right_below
    if int(lower.sum()) < 4 or int(upper.sum()) < 4:
        return 0.0, None, False, None

    lower_residual = float(np.median(residual[lower]))
    upper_residual = float(np.median(residual[upper]))
    lower_projection = float(np.median(projection[lower]))
    upper_projection = float(np.median(projection[upper]))

    if lower_residual >= STROKE_RESIDUAL and upper_residual >= STROKE_RESIDUAL:
        strong = ring & (residual >= STROKE_RESIDUAL)
        stroke_color = _as_color(np.median(pixels[strong], axis=0))
        return 1.0, stroke_color, False, None

    if lower_residual >= STROKE_RESIDUAL + 10.0 and upper_residual <= 12.0 and lower_residual - upper_residual >= 25.0:
        strong = lower & (residual >= STROKE_RESIDUAL)
        return 0.0, None, True, _as_color(np.median(pixels[strong], axis=0))
    if upper_residual >= STROKE_RESIDUAL + 10.0 and lower_residual <= 12.0 and upper_residual - lower_residual >= 25.0:
        strong = upper & (residual >= STROKE_RESIDUAL)
        return 0.0, None, True, _as_color(np.median(pixels[strong], axis=0))

    if lower_projection - upper_projection >= 0.22 and lower_projection >= 0.55:
        strong = lower & (projection >= 0.45)
        return 0.0, None, True, _as_color(np.median(pixels[strong], axis=0))
    if upper_projection - lower_projection >= 0.22 and upper_projection >= 0.55:
        strong = upper & (projection >= 0.45)
        return 0.0, None, True, _as_color(np.median(pixels[strong], axis=0))
    return 0.0, None, False, None


def _ring_residual(
    sample: GlyphSample,
    ring: npt.NDArray[np.bool_],
    text_color: Color,
) -> npt.NDArray[np.float32] | None:
    if int(ring.sum()) < 3:
        return None
    pixels = sample.rgb[ring].astype(np.float32)
    background = sample.background[ring]
    ink_color = np.array(text_color, dtype=np.float32)
    vector = ink_color - background
    denominator = np.sum(vector * vector, axis=1)
    denominator = np.where(denominator < 1.0, 1.0, denominator)
    projection = np.sum((pixels - background) * vector, axis=1) / denominator
    closest = background + np.clip(projection, 0.0, 1.0)[:, None] * vector
    return np.asarray(np.linalg.norm(pixels - closest, axis=1), dtype=np.float32)
