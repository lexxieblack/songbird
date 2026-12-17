"""Word, line, and paragraph models produced by OCR and consumed by redrawing."""

import math
from typing import Literal

from pydantic import BaseModel, Field

Color = tuple[int, int, int]


class Box(BaseModel):
    """A text rectangle, optionally rotated clockwise around its center."""

    left: float
    top: float
    right: float
    bottom: float
    angle: float = 0.0

    @property
    def width(self) -> float:
        return max(0.0, self.right - self.left)

    @property
    def height(self) -> float:
        return max(0.0, self.bottom - self.top)

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2, (self.top + self.bottom) / 2)

    def corners(self) -> list[tuple[float, float]]:
        """Return corners after applying the rotation, clockwise in image coordinates."""
        cx, cy = self.center
        cos_a, sin_a = math.cos(self.angle), math.sin(self.angle)
        half_w, half_h = self.width / 2, self.height / 2
        return [
            (
                cx + x * cos_a - y * sin_a,
                cy + x * sin_a + y * cos_a,
            )
            for x, y in (
                (-half_w, -half_h),
                (half_w, -half_h),
                (half_w, half_h),
                (-half_w, half_h),
            )
        ]

    def aabb(self) -> tuple[float, float, float, float]:
        points = self.corners()
        return (
            min(x for x, _ in points),
            min(y for _, y in points),
            max(x for x, _ in points),
            max(y for _, y in points),
        )


class TextStyle(BaseModel):
    """Colors, background class, and font hints estimated from an image patch."""

    text_color: Color = (0, 0, 0)
    background_kind: Literal["flat", "gradient", "textured"] = "flat"
    background_color: Color = (255, 255, 255)
    background_start: Color = (255, 255, 255)
    background_end: Color = (255, 255, 255)
    gradient_direction: Literal["vertical", "horizontal"] | None = None
    bold: bool = False
    italic: bool = False
    font_size: float = 0.0
    stroke_width: float = 0.0
    stroke_color: Color | None = None
    shadow: bool = False
    shadow_color: Color | None = None
    reliable: bool = True


class TextWord(BaseModel):
    text: str
    box: Box
    confidence: float = 0.0
    language: str | None = None


class TextLine(BaseModel):
    words: list[TextWord] = Field(default_factory=list)
    box: Box
    baseline: float | None = None
    text: str = ""
    translated: str = ""
    style: TextStyle = Field(default_factory=TextStyle)
    erase_box: Box | None = None
    font_size: int = 0
    overflow: bool = False


class TextParagraph(BaseModel):
    lines: list[TextLine] = Field(default_factory=list)
    box: Box
    text: str = ""
    translated: str = ""
