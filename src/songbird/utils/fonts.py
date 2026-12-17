"""Locate a font that can draw the target language on this host."""

from functools import lru_cache
from pathlib import Path

# (path, face index inside a .ttc)
Face = tuple[str, int]

_LATIN_REGULAR: tuple[Face, ...] = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0),
)
_LATIN_BOLD: tuple[Face, ...] = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 1),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    *_LATIN_REGULAR,
)
_LATIN_ITALIC: tuple[Face, ...] = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf", 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 2),
    ("/System/Library/Fonts/Supplemental/Arial Italic.ttf", 0),
    *_LATIN_REGULAR,
)
_LATIN_BOLD_ITALIC: tuple[Face, ...] = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf", 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 3),
    ("/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf", 0),
    *_LATIN_BOLD,
    *_LATIN_ITALIC,
    *_LATIN_REGULAR,
)
_UNIVERSAL: tuple[Face, ...] = (
    ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
)
# Debian's NotoSansCJK-Regular.ttc packs JP, KR, SC, and TC in this order.
_NOTO_CJK: tuple[Face, ...] = (
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", 0),
)
_NOTO_CJK_BOLD: tuple[Face, ...] = (
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", 0),
)

_LANGUAGE_FONTS: dict[str, tuple[Face, ...]] = {
    "ja": (
        ("/usr/share/fonts/opentype/noto/NotoSansCJKjp-Regular.otf", 0),
        *_NOTO_CJK,
        ("/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc", 0),
        *_UNIVERSAL,
    ),
    "zh": (
        ("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf", 0),
        *_NOTO_CJK,
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
        *_UNIVERSAL,
    ),
    "ko": (
        ("/usr/share/fonts/opentype/noto/NotoSansCJKkr-Regular.otf", 0),
        *_NOTO_CJK,
        ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 0),
        *_UNIVERSAL,
    ),
    "ar": (
        ("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf", 0),
        *_UNIVERSAL,
    ),
    "he": (
        ("/usr/share/fonts/truetype/noto/NotoSansHebrew-Regular.ttf", 0),
        *_UNIVERSAL,
    ),
    "th": (
        ("/usr/share/fonts/truetype/noto/NotoSansThai-Regular.ttf", 0),
        *_UNIVERSAL,
    ),
    "hi": (
        ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf", 0),
        *_UNIVERSAL,
    ),
}

_LANGUAGE_BOLD: dict[str, tuple[Face, ...]] = {
    "ja": (
        ("/usr/share/fonts/opentype/noto/NotoSansCJKjp-Bold.otf", 0),
        *_NOTO_CJK_BOLD,
        ("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", 0),
    ),
    "zh": (
        ("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf", 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
        ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", 2),
        ("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", 0),
    ),
    "ko": (
        ("/usr/share/fonts/opentype/noto/NotoSansCJKkr-Bold.otf", 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 1),
        ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", 1),
    ),
    "ar": (("/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf", 0),),
    "he": (("/usr/share/fonts/truetype/noto/NotoSansHebrew-Bold.ttf", 0),),
    "th": (("/usr/share/fonts/truetype/noto/NotoSansThai-Bold.ttf", 0),),
    "hi": (("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf", 0),),
}

_LANGUAGE_ITALIC: dict[str, tuple[Face, ...]] = {}


@lru_cache(maxsize=64)
def pick_font(language: str, *, bold: bool = False, italic: bool = False) -> Face | None:
    """First installed font for the language and style, then a Latin or universal fallback."""
    candidates: list[Face] = []
    if bold:
        candidates.extend(_LANGUAGE_BOLD.get(language, ()))
    if italic:
        candidates.extend(_LANGUAGE_ITALIC.get(language, ()))
    candidates.extend(_LANGUAGE_FONTS.get(language, ()))
    if bold and italic:
        candidates.extend(_LATIN_BOLD_ITALIC)
    elif bold:
        candidates.extend(_LATIN_BOLD)
    elif italic:
        candidates.extend(_LATIN_ITALIC)
    else:
        candidates.extend(_LATIN_REGULAR)
    candidates.extend(_UNIVERSAL)
    for face in candidates:
        if Path(face[0]).is_file():
            return face
    return None
