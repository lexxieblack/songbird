"""Tesseract OCR: run the CLI, then turn its word TSV into paragraphs."""

from __future__ import annotations

import csv
import io
import math
import re
import subprocess
from typing import NamedTuple

import cv2
import numpy as np
from numpy import typing as npt
from PIL import Image, ImageOps

from songbird.models.image_translation import ImageTranslationError
from songbird.models.ocr import Box, TextLine, TextParagraph, TextWord
from songbird.utils import text_style
from songbird.utils.languages import find_language
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

MIN_CONFIDENCE = 30
SPARSE_MIN_CONFIDENCE = 55
SPARSE_AVG_CONFIDENCE = 70
GRAY_AVG_CONFIDENCE = 80
MIN_BOX_HEIGHT = 6
MAX_WORDS = 2000
# psm 3 reads mixed blocks; psm 6 merges columns and headings into one block often enough to hurt.
PAGE_SEGMENTATION = "3"
SPARSE_SEGMENTATION = "11"
PARAGRAPH_GAP_FACTOR = 1.8


class _Run(NamedTuple):
    origin: int
    block: int
    paragraph: int
    line: int
    segment: int
    box: Box
    words: list[TextWord]
    text: str


def read_text(image: Image.Image, language_set: str, binary: str) -> list[TextParagraph]:
    """Run dense and sparse tesseract passes, retrying once when the page is visibly tilted."""
    paragraphs = _paragraphs_from_runs(_ocr_runs(image, language_set, binary))
    angle = _consensus_skew(image, paragraphs)
    if angle is None:
        return paragraphs
    rotated_image, matrix = _rotate_image(image, angle)
    deskewed = _paragraphs_from_runs(_ocr_runs(rotated_image, language_set, binary))
    if not deskewed:
        return paragraphs
    _map_paragraphs_back(deskewed, matrix, angle)
    if _prefer_deskewed(paragraphs, deskewed):
        return deskewed
    return paragraphs


def _ocr_runs(image: Image.Image, language_set: str, binary: str) -> list[_Run]:
    dense = _parse_runs(
        _run_tesseract(image, language_set, binary, psm=PAGE_SEGMENTATION),
        page_height=image.height,
        origin=0,
    )
    dense = [run for run in dense if _useful_dense_run(run)]
    sparse = _parse_runs(
        _run_tesseract(image, language_set, binary, psm=SPARSE_SEGMENTATION),
        page_height=image.height,
        min_confidence=SPARSE_MIN_CONFIDENCE,
        origin=1,
    )
    sparse = [run for run in sparse if _useful_sparse_run(run, image.height)]
    merged = _merge_runs(dense, sparse)
    gray = ImageOps.grayscale(image).convert("RGB")
    gray_extra = _parse_runs(
        _run_tesseract(gray, language_set, binary, psm=PAGE_SEGMENTATION),
        page_height=image.height,
        min_confidence=SPARSE_MIN_CONFIDENCE,
        origin=1,
    )
    for candidate in sorted(
        (run for run in gray_extra if _useful_sparse_run(run, image.height) and _average_confidence(run) >= GRAY_AVG_CONFIDENCE),
        key=_average_confidence,
        reverse=True,
    ):
        if any(_overlap_ratio(candidate.box, existing.box) >= 0.25 for existing in merged):
            continue
        merged.append(candidate)
    return merged


def _useful_dense_run(run: _Run) -> bool:
    if sum(character.isalpha() for character in run.text) < 2:
        return False
    return _average_confidence(run) >= 50.0


def _useful_sparse_run(run: _Run, page_height: int) -> bool:
    if sum(character.isalpha() for character in run.text) < 3:
        return False
    if not any(len(word.text.strip()) >= 3 and any(character.isalpha() for character in word.text) for word in run.words):
        return False
    minimum_height = max(8.0, page_height * 0.006)
    if run.box.height < minimum_height:
        return False
    return _average_confidence(run) >= SPARSE_AVG_CONFIDENCE


def _average_confidence(run: _Run) -> float:
    return sum(word.confidence for word in run.words) / max(1, len(run.words))


def _normalized_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _merge_runs(primary: list[_Run], extra: list[_Run]) -> list[_Run]:
    """Add useful sparse lines and let a longer sparse line replace a truncated dense line."""
    kept = list(primary)
    ordered_extra = sorted(extra, key=_average_confidence, reverse=True)
    for candidate in ordered_extra:
        overlaps = [(index, _overlap_ratio(candidate.box, existing.box)) for index, existing in enumerate(kept)]
        strong = [(index, ratio) for index, ratio in overlaps if ratio >= 0.35]
        if not strong:
            kept.append(candidate)
            continue
        best_index, _ = max(strong, key=lambda item: item[1])
        existing = kept[best_index]
        candidate_text = _normalized_text(candidate.text)
        existing_text = _normalized_text(existing.text)
        if (
            existing_text
            and existing_text in candidate_text
            and candidate_text.count(existing_text) == 1
            and len(candidate_text) > len(existing_text) + 2
            and len(candidate.words) >= len(existing.words)
            and _average_confidence(candidate) >= max(SPARSE_AVG_CONFIDENCE, _average_confidence(existing) * 0.8)
        ):
            kept[best_index] = candidate._replace(
                origin=existing.origin,
                block=existing.block,
                paragraph=existing.paragraph,
                line=existing.line,
                segment=existing.segment,
            )
    return kept


def _overlap_ratio(first: Box, second: Box) -> float:
    first_left, first_top, first_right, first_bottom = first.aabb()
    second_left, second_top, second_right, second_bottom = second.aabb()
    overlap_width = min(first_right, second_right) - max(first_left, second_left)
    overlap_height = min(first_bottom, second_bottom) - max(first_top, second_top)
    if overlap_width <= 0 or overlap_height <= 0:
        return 0.0
    smaller = max(1.0, min(first.width * first.height, second.width * second.height))
    return overlap_width * overlap_height / smaller


def _run_tesseract(image: Image.Image, language_set: str, binary: str, *, psm: str) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    try:
        result = subprocess.run(
            [binary, "stdin", "stdout", "-l", language_set, "--psm", psm, "tsv"],
            input=buffer.getvalue(),
            capture_output=True,
            check=False,
        )
    except OSError as e:
        raise ImageTranslationError("The OCR engine (tesseract) is not installed on this host.") from e

    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip()
        raise ImageTranslationError(f"The OCR engine could not read that image: {detail[:200]}")
    return result.stdout.decode("utf-8")


def _consensus_skew(image: Image.Image, paragraphs: list[TextParagraph]) -> float | None:
    """Return the majority tilt of the page's detected lines, ignoring a few outliers."""
    candidates: list[float] = []
    for paragraph in paragraphs:
        for line in paragraph.lines:
            angle = text_style.measure_line_angle(image, line.box)
            if angle is not None:
                candidates.append(angle)
    if len(candidates) < 2:
        return None
    positive = [value for value in candidates if value > 0]
    negative = [value for value in candidates if value < 0]
    if len(positive) == len(negative):
        return None
    majority = positive if len(positive) > len(negative) else negative
    if len(majority) < 2:
        return None
    initial = sorted(majority)[len(majority) // 2]
    consistent = [value for value in majority if abs(value - initial) <= math.radians(10.0)]
    if len(consistent) < 2:
        return None
    return sorted(consistent)[len(consistent) // 2]


def _rotate_image(image: Image.Image, angle: float) -> tuple[Image.Image, npt.NDArray[np.float64]]:
    pixels = np.asarray(image.convert("RGB"))
    height, width = pixels.shape[:2]
    matrix = np.asarray(cv2.getRotationMatrix2D((width / 2, height / 2), math.degrees(angle), 1.0), dtype=np.float64)
    cos_a, sin_a = abs(float(matrix[0, 0])), abs(float(matrix[0, 1]))
    new_width = max(1, int(math.ceil(width * cos_a + height * sin_a)))
    new_height = max(1, int(math.ceil(height * cos_a + width * sin_a)))
    matrix[0, 2] += new_width / 2 - width / 2
    matrix[1, 2] += new_height / 2 - height / 2
    rotated = cv2.warpAffine(
        pixels,
        matrix,
        (new_width, new_height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )
    return Image.fromarray(rotated), matrix


def _map_paragraphs_back(
    paragraphs: list[TextParagraph],
    matrix: npt.NDArray[np.float64],
    angle: float,
) -> None:
    rotation = matrix[:, :2]
    translation_x, translation_y = float(matrix[0, 2]), float(matrix[1, 2])

    def unrotate(x: float, y: float) -> tuple[float, float]:
        delta_x, delta_y = x - translation_x, y - translation_y
        return (
            float(rotation[0, 0]) * delta_x + float(rotation[1, 0]) * delta_y,
            float(rotation[0, 1]) * delta_x + float(rotation[1, 1]) * delta_y,
        )

    for paragraph in paragraphs:
        for line in paragraph.lines:
            center_x, center_y = unrotate(*line.box.center)
            width, height = line.box.width, line.box.height
            line.box = Box(
                left=center_x - width / 2,
                top=center_y - height / 2,
                right=center_x + width / 2,
                bottom=center_y + height / 2,
                angle=angle,
            )
            for word in line.words:
                word_center_x, word_center_y = unrotate(*word.box.center)
                word_width, word_height = word.box.width, word.box.height
                word.box = Box(
                    left=word_center_x - word_width / 2,
                    top=word_center_y - word_height / 2,
                    right=word_center_x + word_width / 2,
                    bottom=word_center_y + word_height / 2,
                    angle=angle,
                )
            line.erase_box = _cover_box(line.box, line.words)
            line.text = join_words([word.text for word in line.words])
        corners = [corner for line in paragraph.lines for corner in line.box.corners()]
        if corners:
            paragraph.box = Box(
                left=min(x for x, _ in corners),
                top=min(y for _, y in corners),
                right=max(x for x, _ in corners),
                bottom=max(y for _, y in corners),
            )


def _word_count(paragraphs: list[TextParagraph]) -> int:
    return sum(len(line.words) for paragraph in paragraphs for line in paragraph.lines)


def _mean_confidence(paragraphs: list[TextParagraph]) -> float:
    words = [word for paragraph in paragraphs for line in paragraph.lines for word in line.words]
    if not words:
        return 0.0
    return sum(word.confidence for word in words) / len(words)


def _prefer_deskewed(original: list[TextParagraph], deskewed: list[TextParagraph]) -> bool:
    original_words = _word_count(original)
    deskewed_words = _word_count(deskewed)
    if deskewed_words < max(1, int(original_words * 0.8)):
        return False
    return _mean_confidence(deskewed) >= _mean_confidence(original) - 1.0


def _confidence_score(paragraphs: list[TextParagraph]) -> float:
    return sum(word.confidence for paragraph in paragraphs for line in paragraph.lines for word in line.words)


def parse_tsv(tsv: str, page_height: int | None = None) -> list[TextParagraph]:
    """Group tesseract word rows into lines, columns, and paragraphs."""
    return _paragraphs_from_runs(_parse_runs(tsv, page_height))


def _parse_runs(
    tsv: str,
    page_height: int | None = None,
    *,
    min_confidence: int = MIN_CONFIDENCE,
    origin: int = 0,
) -> list[_Run]:
    minimum_height = max(MIN_BOX_HEIGHT, round((page_height or 0) * 0.004))
    rows: dict[tuple[int, int, int, int], list[TextWord]] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        if row.get("level") != "5" or not text:
            continue
        try:
            confidence = float(row["conf"])
            left, top, width, height = (float(row[key]) for key in ("left", "top", "width", "height"))
            page_num, block_num, par_num, line_num = (int(row[key]) for key in ("page_num", "block_num", "par_num", "line_num"))
        except (KeyError, TypeError, ValueError):
            continue
        if confidence < min_confidence or width <= 0 or height <= 0:
            continue
        key = (page_num, block_num, par_num, line_num)
        rows.setdefault(key, []).append(
            TextWord(
                text=text,
                box=Box(left=left, top=top, right=left + width, bottom=top + height),
                confidence=confidence,
            )
        )

    runs: list[_Run] = []
    for (_, block_num, par_num, line_num), words in rows.items():
        for segment, word_run in enumerate(split_run(_filter_outlier_words(words))):
            word_run = _drop_edge_noise(word_run)
            if not word_run:
                continue
            text = join_words([word.text for word in word_run])
            if not looks_translatable(text):
                continue
            box = _words_box(word_run)
            if box.height < minimum_height or box.width <= 0:
                continue
            runs.append(
                _Run(
                    origin=origin,
                    block=block_num,
                    paragraph=par_num,
                    line=line_num,
                    segment=segment,
                    box=box,
                    words=word_run,
                    text=text,
                )
            )

    return runs


def _paragraphs_from_runs(runs: list[_Run]) -> list[TextParagraph]:
    runs = _merge_line_fragments(runs)
    dense_runs = [run for run in runs if run.origin != 1]
    extra_runs = [run for run in runs if run.origin == 1]
    paragraphs = _dense_paragraphs(dense_runs)
    extras = _extra_paragraphs(extra_runs)
    if extras:
        paragraphs = sorted([*paragraphs, *extras], key=lambda paragraph: (paragraph.box.top, paragraph.box.left))
    return _cap_words(paragraphs, MAX_WORDS)


def _dense_paragraphs(runs: list[_Run]) -> list[TextParagraph]:
    paragraphs: list[TextParagraph] = []
    for column in _column_groups(runs):
        grouped: dict[tuple[int, int, int, int], list[_Run]] = {}
        for entry in column:
            grouped.setdefault((entry.origin, entry.block, entry.paragraph, entry.segment), []).append(entry)
        ordered_groups = sorted(
            grouped.values(),
            key=lambda group: (min(run.box.top for run in group), min(run.box.left for run in group)),
        )
        for group in ordered_groups:
            for piece in _split_paragraph(group):
                paragraph = _make_paragraph(piece)
                if looks_translatable(paragraph.text):
                    paragraphs.append(paragraph)
    return paragraphs


def _extra_paragraphs(runs: list[_Run]) -> list[TextParagraph]:
    paragraphs: list[TextParagraph] = []
    for column in _column_groups(runs):
        for piece in _split_paragraph(column):
            paragraph = _make_paragraph(piece)
            if looks_translatable(paragraph.text):
                paragraphs.append(paragraph)
    return paragraphs


def _merge_line_fragments(runs: list[_Run]) -> list[_Run]:
    """Join sparse-pass fragments that sit beside each other on the same visual line."""
    merged = list(runs)
    changed = True
    while changed:
        changed = False
        for first_index, first in enumerate(merged):
            if first.origin != 1:
                continue
            for second_index in range(first_index + 1, len(merged)):
                second = merged[second_index]
                if second.origin != 1 or not _fragments_on_one_line(first, second):
                    continue
                merged[first_index] = _join_line_fragments(first, second)
                del merged[second_index]
                changed = True
                break
            if changed:
                break
    return merged


def _fragments_on_one_line(first: _Run, second: _Run) -> bool:
    overlap_y = min(first.box.bottom, second.box.bottom) - max(first.box.top, second.box.top)
    min_height = min(first.box.height, second.box.height)
    if min_height <= 0 or overlap_y < 0.5 * min_height:
        return False
    horizontal_gap = max(first.box.left, second.box.left) - min(first.box.right, second.box.right)
    max_height = max(first.box.height, second.box.height)
    return -1.0 <= horizontal_gap <= 0.5 * max_height


def _contains_rtl(text: str) -> bool:
    return any(0x0590 <= ord(character) <= 0x08FF for character in text)


def _join_line_fragments(first: _Run, second: _Run) -> _Run:
    rtl = _contains_rtl(first.text + second.text)
    ordered = sorted([first, second], key=lambda run: run.box.left, reverse=rtl)
    words = [word for run in ordered for word in run.words]
    return first._replace(
        box=_words_box(words),
        words=words,
        text=join_words([word.text for word in words]),
    )


def _cover_box(box: Box, words: list[TextWord]) -> Box:
    """Extent needed to erase descenders and punctuation trimmed from the layout box."""
    if not words:
        return box
    full_top = min(word.box.top for word in words)
    full_bottom = max(word.box.bottom for word in words)
    extra_top = max(0.0, box.top - full_top)
    extra_bottom = max(0.0, full_bottom - box.bottom)
    allowance = 0.3 * max(1.0, box.height)
    return Box(
        left=box.left,
        top=box.top - min(extra_top, allowance),
        right=box.right,
        bottom=box.bottom + min(extra_bottom, allowance),
    )


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _words_box(words: list[TextWord]) -> Box:
    """Use median vertical edges so one word box stretched over artwork cannot inflate a line."""
    left = min(word.box.left for word in words)
    right = max(word.box.right for word in words)
    top = _median([word.box.top for word in words])
    bottom = _median([word.box.bottom for word in words])
    if bottom <= top:
        top = min(word.box.top for word in words)
        bottom = max(word.box.bottom for word in words)
    return Box(left=left, top=top, right=right, bottom=bottom)


def _drop_edge_noise(words: list[TextWord]) -> list[TextWord]:
    cleaned = list(words)
    while cleaned and _is_edge_noise(cleaned[0]):
        cleaned.pop(0)
    while cleaned and _is_edge_noise(cleaned[-1]):
        cleaned.pop()
    return cleaned


def _is_edge_noise(word: TextWord) -> bool:
    token = word.text.strip()
    if len(token) != 1:
        return False
    if token.isdigit() or token.isupper():
        return False
    if not token.isalnum():
        return True
    return token.isascii() and token.islower() and word.confidence < 85.0


def _filter_outlier_words(words: list[TextWord]) -> list[TextWord]:
    """Drop a stray giant token that stretches a line's box over unrelated artwork."""
    if len(words) < 2:
        return words
    heights = sorted(word.box.height for word in words)
    reference = heights[(len(heights) - 1) // 2]
    if reference <= 0:
        return words
    return [word for word in words if word.box.height <= 2.2 * reference or (word.confidence >= 85 and len(word.text) > 2)]


def _column_groups(runs: list[_Run]) -> list[list[_Run]]:
    """Order runs by columns when they overlap vertically, and top-to-bottom otherwise."""
    intervals = sorted(runs, key=lambda run: run.box.left)
    clusters: list[list[_Run]] = []
    current: list[_Run] = []
    right = float("-inf")
    for run in intervals:
        if current and run.box.left > right:
            clusters.append(current)
            current = []
            right = float("-inf")
        current.append(run)
        right = max(right, run.box.right)
    if current:
        clusters.append(current)

    bounds = [
        (
            min(run.box.top for run in cluster),
            max(run.box.bottom for run in cluster),
            cluster,
        )
        for cluster in clusters
    ]
    components: list[tuple[float, float, list[list[_Run]]]] = []
    for top, bottom, cluster in sorted(bounds, key=lambda item: item[0]):
        if components and top < components[-1][1]:
            component_top, component_bottom, members = components[-1]
            members.append(cluster)
            components[-1] = (min(component_top, top), max(component_bottom, bottom), members)
        else:
            components.append((top, bottom, [cluster]))

    ordered: list[list[_Run]] = []
    for _, _, members in components:
        for cluster in sorted(members, key=lambda runs_in_column: min(run.box.left for run in runs_in_column)):
            ordered.append(cluster)
    return ordered


def _split_paragraph(runs: list[_Run]) -> list[list[_Run]]:
    ordered = sorted(runs, key=lambda run: (run.box.top, run.box.left))
    if len(ordered) < 2:
        return [ordered]
    heights = sorted(run.box.height for run in ordered)
    typical_height = heights[len(heights) // 2]
    groups: list[list[_Run]] = [[ordered[0]]]
    for previous, run in zip(ordered, ordered[1:], strict=False):
        if _starts_new_paragraph(previous, run, typical_height):
            groups.append([run])
        else:
            groups[-1].append(run)
    return groups


def _starts_new_paragraph(previous: _Run, following: _Run, typical_height: float) -> bool:
    smaller = max(1.0, min(previous.box.height, following.box.height))
    larger = max(previous.box.height, following.box.height)
    if larger > 1.8 * smaller:
        return True
    gap = following.box.top - previous.box.bottom
    if gap > PARAGRAPH_GAP_FACTOR * max(typical_height, previous.box.height):
        return True
    overlap_y = min(previous.box.bottom, following.box.bottom) - max(previous.box.top, following.box.top)
    overlap_x = min(previous.box.right, following.box.right) - max(previous.box.left, following.box.left)
    if overlap_x <= 0:
        return True
    min_height = max(1.0, min(previous.box.height, following.box.height))
    min_width = max(1.0, min(previous.box.width, following.box.width))
    return overlap_y > max(2.0, 0.15 * min_height) and overlap_x < 0.5 * min_width


def _make_paragraph(runs: list[_Run]) -> TextParagraph:
    lines = [
        TextLine(words=run.words, box=run.box, text=run.text, erase_box=_cover_box(run.box, run.words))
        for run in sorted(runs, key=lambda run: (run.box.top, run.box.left))
    ]
    box = Box(
        left=min(line.box.left for line in lines),
        top=min(line.box.top for line in lines),
        right=max(line.box.right for line in lines),
        bottom=max(line.box.bottom for line in lines),
    )
    return TextParagraph(lines=lines, box=box, text=" ".join(join_lines([line.text for line in lines]).split()))


def _cap_words(paragraphs: list[TextParagraph], limit: int) -> list[TextParagraph]:
    total = sum(len(line.words) for paragraph in paragraphs for line in paragraph.lines)
    if total <= limit:
        return paragraphs
    capped: list[TextParagraph] = []
    kept = 0
    for paragraph in paragraphs:
        kept_lines: list[TextLine] = []
        for line in paragraph.lines:
            if kept + len(line.words) > limit:
                logger.warning("OCR word limit reached", limit=limit, total=total)
                if kept_lines:
                    kept_lines_box = _lines_box(kept_lines)
                    capped.append(
                        TextParagraph(
                            lines=kept_lines,
                            box=kept_lines_box,
                            text=" ".join(join_lines([item.text for item in kept_lines]).split()),
                        )
                    )
                return capped
            kept += len(line.words)
            kept_lines.append(line)
        if kept_lines:
            capped.append(
                TextParagraph(
                    lines=kept_lines,
                    box=_lines_box(kept_lines),
                    text=" ".join(join_lines([item.text for item in kept_lines]).split()),
                )
            )
    return capped


def _lines_box(lines: list[TextLine]) -> Box:
    return Box(
        left=min(line.box.left for line in lines),
        top=min(line.box.top for line in lines),
        right=max(line.box.right for line in lines),
        bottom=max(line.box.bottom for line in lines),
    )


def split_run(words: list[TextWord]) -> list[list[TextWord]]:
    """Split a line on wide horizontal gaps while preserving tesseract's reading order."""
    if not words:
        return []
    threshold = 1.5 * max(word.box.height for word in words)
    runs: list[list[TextWord]] = [[words[0]]]
    for previous, word in zip(words, words[1:], strict=False):
        gap = max(previous.box.left, word.box.left) - min(previous.box.right, word.box.right)
        if gap > threshold:
            runs.append([word])
        else:
            runs[-1].append(word)
    return runs


def join_words(words: list[str]) -> str:
    text = words[0]
    for word in words[1:]:
        text += word if is_cjk(text[-1]) and is_cjk(word[0]) else f" {word}"
    return text


def join_lines(lines: list[str]) -> str:
    """Join wrapped lines, joining hyphenated words and CJK, but never inventing word splits."""
    text = ""
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if not text:
            text = line
        elif text.endswith("-") and len(text) >= 2 and text[-2].isalpha() and line[0].isalpha():
            text = text[:-1] + line
        elif is_cjk(text[-1]) and is_cjk(line[0]):
            text += line
        else:
            text += " " + line
    return text


def is_cjk(char: str) -> bool:
    code = ord(char)
    return (
        0x3040 <= code <= 0x30FF  # kana
        or 0x3400 <= code <= 0x4DBF  # CJK extension A
        or 0x4E00 <= code <= 0x9FFF  # CJK unified
        or 0xAC00 <= code <= 0xD7AF  # hangul
    )


def looks_translatable(text: str) -> bool:
    stripped = text.strip()
    if not any(char.isalpha() for char in stripped):
        return False
    if re.fullmatch(r"\S+\s?@\s?\S+\.\S+", stripped):
        return False
    return not stripped.lower().startswith(("http://", "https://", "www."))


def tesseract_language(language: str) -> str | None:
    """Map a language name or code to tesseract's ISO 639-2/T code."""
    code = getattr(find_language(language), "alpha_3", None)
    if not isinstance(code, str):
        return None
    return "chi_sim" if code == "zho" else code


def resolve_languages(configured: str, source_lang: str, binary: str) -> str:
    """Prefer the requested source language, and fail loudly when its data is missing."""
    available = available_languages(binary)
    if source_lang and source_lang.lower() != "auto":
        requested = tesseract_language(source_lang)
        if requested is None:
            raise ImageTranslationError(f"I don't recognise '{source_lang}' as a language.")
        if available and requested not in available:
            installed = ", ".join(sorted(code for code in available if code not in {"osd", "eu"})) or "none"
            raise ImageTranslationError(
                f"The OCR language pack for {source_lang} ({requested}) is not installed. "
                f"Installed packs: {installed}. Ask for it with /feedback."
            )
        return requested

    requested_set = [code for code in configured.split("+") if code and (not available or code in available)]
    if requested_set:
        return "+".join(requested_set)
    if "eng" in available:
        return "eng"
    if available:
        return sorted(available)[0]
    return configured


def available_languages(binary: str) -> frozenset[str]:
    try:
        result = subprocess.run(
            [binary, "--list-langs"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return frozenset()

    output = f"{result.stdout}\n{result.stderr}"
    return frozenset(line.strip() for line in output.splitlines() if line.strip() and "List of available" not in line)
