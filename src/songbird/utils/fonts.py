"""Locate a font that can draw the target language on this host."""

from functools import lru_cache
from pathlib import Path

# (path, face index inside a .ttc)
Face = tuple[str, int]

_LATIN: tuple[Face, ...] = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0),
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


@lru_cache(maxsize=32)
def pick_font(language: str) -> Face | None:
    """First installed font for the language, then a Latin or universal fallback."""
    for face in (*_LANGUAGE_FONTS.get(language, ()), *_LATIN, *_UNIVERSAL):
        if Path(face[0]).is_file():
            return face
    return None
