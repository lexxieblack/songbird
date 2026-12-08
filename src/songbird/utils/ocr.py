"""Tesseract OCR: run the CLI, then turn its word TSV into line boxes."""

import csv
import io
import re
import subprocess
from typing import TYPE_CHECKING

from pydantic import BaseModel

from songbird.models.image_translation import ImageTranslationError
from songbird.utils.languages import find_language

if TYPE_CHECKING:
    from PIL import Image

MIN_CONFIDENCE = 30
MIN_BOX_HEIGHT = 8
MAX_BOXES = 60
# psm 6 ("uniform block") reads screenshots far better than the default auto layout.
PAGE_SEGMENTATION = "6"

_Word = tuple[int, int, int, int, str]


class TextBox(BaseModel):
    """One line of OCR text, in pixels, plus where its translation was drawn."""

    top: int
    left: int
    bottom: int
    right: int
    text: str
    translated: str = ""
    font_size: int = 0
    overflow: bool = False

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


def read_text(image: "Image.Image", language_set: str, binary: str) -> list[TextBox]:
    """Run tesseract on an image and return its lines in reading order."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    try:
        result = subprocess.run(
            [binary, "stdin", "stdout", "-l", language_set, "--psm", PAGE_SEGMENTATION, "tsv"],
            input=buffer.getvalue(),
            capture_output=True,
            check=False,
        )
    except OSError as e:
        raise ImageTranslationError("The OCR engine (tesseract) is not installed on this host.") from e

    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip()
        raise ImageTranslationError(f"The OCR engine could not read that image: {detail[:200]}")

    return parse_tsv(result.stdout.decode("utf-8"))


def parse_tsv(tsv: str) -> list[TextBox]:
    """Group tesseract's word rows into lines, splitting runs that sit far apart."""
    lines: dict[tuple[str, str, str, str], list[_Word]] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        text = (row.get("text") or "").strip()
        if row.get("level") != "5" or not text:
            continue
        try:
            confidence = float(row["conf"])
        except (KeyError, TypeError, ValueError):
            continue
        if confidence < MIN_CONFIDENCE:
            continue
        left, top, width, height = (int(row[key]) for key in ("left", "top", "width", "height"))
        key = (row["page_num"], row["block_num"], row["par_num"], row["line_num"])
        lines.setdefault(key, []).append((left, top, left + width, top + height, text))

    boxes: list[TextBox] = []
    for words in lines.values():
        # Tesseract joins a button and a footer into one "line"; split runs with a wide gap.
        for run in split_run(words):
            text = join_words([word[4] for word in run])
            if not looks_translatable(text):
                continue
            box = TextBox(
                top=min(word[1] for word in run),
                left=min(word[0] for word in run),
                bottom=max(word[3] for word in run),
                right=max(word[2] for word in run),
                text=text,
            )
            if box.height >= MIN_BOX_HEIGHT and box.width > 0:
                boxes.append(box)

    boxes.sort(key=lambda box: (box.top, box.left))
    return boxes[:MAX_BOXES]


def split_run(words: list[_Word]) -> list[list[_Word]]:
    ordered = sorted(words, key=lambda word: word[0])
    gaps = [following[0] - word[2] for word, following in zip(ordered, ordered[1:], strict=False)]
    if not gaps:
        return [ordered]
    threshold = 1.5 * max(word[3] - word[1] for word in ordered)
    runs: list[list[_Word]] = [[ordered[0]]]
    for gap, word in zip(gaps, ordered[1:], strict=False):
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
            installed = ", ".join(sorted(code for code in available if code not in {"osd", "equ"})) or "none"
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
