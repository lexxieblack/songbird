"""Read inbound Discord attachments into prompt text and inline images."""

import io
import warnings
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import Protocol

from PIL import Image, ImageOps, UnidentifiedImageError
from structlog import BoundLogger

from songbird.config import LLMSettings
from songbird.models.attachments import AttachedImage, AttachedText, AttachmentBatch, SkippedAttachment
from songbird.utils.logging import get_logger

_MAX_IMAGE_PIXELS = 40_000_000
_GENERIC_MIME_TYPES = {"", "application/octet-stream", "binary/octet-stream"}

_TEXT_EXTENSIONS = {
    ".bash",
    ".c",
    ".cfg",
    ".conf",
    ".cpp",
    ".cs",
    ".css",
    ".csv",
    ".env",
    ".go",
    ".h",
    ".hpp",
    ".htm",
    ".html",
    ".ini",
    ".java",
    ".js",
    ".json",
    ".jsx",
    ".log",
    ".lua",
    ".md",
    ".markdown",
    ".php",
    ".py",
    ".rb",
    ".rs",
    ".sh",
    ".sql",
    ".swift",
    ".toml",
    ".ts",
    ".tsv",
    ".tsx",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
    ".zsh",
}
_TEXT_MIME_TYPES = {
    "application/javascript",
    "application/json",
    "application/sql",
    "application/toml",
    "application/x-sh",
    "application/x-yaml",
    "application/xml",
    "application/yaml",
}
_IMAGE_EXTENSIONS = {".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
_IMAGE_MIME_TYPES = {"image/avif", "image/bmp", "image/gif", "image/jpeg", "image/png", "image/tiff", "image/webp"}
_NATIVE_IMAGE_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


class Downloadable(Protocol):
    """The slice of discord.Attachment the loader needs."""

    @property
    def filename(self) -> str: ...

    @property
    def size(self) -> int: ...

    @property
    def content_type(self) -> str | None: ...

    async def read(self) -> bytes: ...


def _classify(filename: str, content_type: str | None) -> str | None:
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    suffix = PurePosixPath(filename.lower()).suffix
    generic = mime in _GENERIC_MIME_TYPES
    if mime.startswith("image/") or mime in _IMAGE_MIME_TYPES or (generic and suffix in _IMAGE_EXTENSIONS):
        return "image"
    if mime.startswith("text/") or mime in _TEXT_MIME_TYPES or (generic and suffix in _TEXT_EXTENSIONS):
        return "text"
    if suffix in _TEXT_EXTENSIONS and not mime.startswith(("image/", "video/", "audio/")):
        return "text"
    return None


def _limit_label(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):g} MB"


def _encode(image: Image.Image, image_format: str) -> bytes:
    buffer = io.BytesIO()
    if image_format == "JPEG":
        image.save(buffer, format="JPEG", quality=88)
    else:
        image.save(buffer, format="PNG")
    return buffer.getvalue()


def _encode_within(frame: Image.Image, max_bytes: int) -> tuple[bytes, str] | None:
    while True:
        has_alpha = "A" in frame.getbands()
        data = _encode(frame, "PNG" if has_alpha else "JPEG")
        mime_type = "image/png" if has_alpha else "image/jpeg"
        if len(data) <= max_bytes:
            return data, mime_type
        if max(frame.size) <= 256:
            return None
        frame = frame.resize(
            (max(1, round(frame.width * 0.75)), max(1, round(frame.height * 0.75))),
            Image.Resampling.LANCZOS,
        )


def _prepare_image(data: bytes, max_bytes: int, max_side: int) -> tuple[bytes, str] | str:
    """Return image bytes and MIME type within the caps, or a skip reason."""
    try:
        with warnings.catch_warnings():
            # The pixel cap below rejects bombs before decoding, so Pillow's warning is noise.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                if source.width * source.height > _MAX_IMAGE_PIXELS:
                    return "image is too large to read"
                native_format = source.format
                if native_format in _NATIVE_IMAGE_MIME and len(data) <= max_bytes and max(source.size) <= max_side:
                    return data, _NATIVE_IMAGE_MIME[native_format]
                frame = ImageOps.exif_transpose(source)
                if max(frame.size) > max_side:
                    frame.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                frame = frame.convert("RGBA" if "A" in frame.getbands() or frame.mode == "P" else "RGB")
                encoded = _encode_within(frame, max_bytes)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        return "not an image I can read"
    if encoded is None:
        return f"image could not be reduced under the {_limit_label(max_bytes)} limit"
    return encoded


class AttachmentLoader:
    """Turn a turn's uploads into prompt text and inline images, skipping what does not fit."""

    def __init__(self, settings: LLMSettings, logger: BoundLogger | None = None) -> None:
        self._enabled = settings.attachments_enabled
        self._max_per_turn = settings.attachments_max_per_turn
        self._max_text_chars = settings.attachments_max_text_chars
        self._max_text_total_chars = settings.attachments_max_text_total_chars
        self._max_image_bytes = settings.attachments_max_image_bytes
        self._max_image_side = settings.attachments_max_image_side
        self._max_total_bytes = settings.attachments_max_total_bytes
        self.logger = logger or get_logger(__name__)

    async def load(self, attachments: Sequence[Downloadable]) -> AttachmentBatch:
        if not self._enabled or not attachments:
            return AttachmentBatch()

        batch = AttachmentBatch()
        text_budget = self._max_text_total_chars
        used_bytes = 0
        for index, attachment in enumerate(attachments):
            filename = attachment.filename or f"attachment-{index + 1}"
            if index >= self._max_per_turn:
                batch.skipped.append(
                    SkippedAttachment(
                        filename=filename,
                        reason=f"only {self._max_per_turn} attachments are read per turn",
                    )
                )
                continue

            kind = _classify(filename, attachment.content_type)
            if kind is None:
                batch.skipped.append(
                    SkippedAttachment(filename=filename, reason="unsupported file type (only text files and images are read)")
                )
                continue
            if attachment.size > self._max_total_bytes or used_bytes + attachment.size > self._max_total_bytes:
                batch.skipped.append(
                    SkippedAttachment(
                        filename=filename,
                        reason=f"larger than the {_limit_label(self._max_total_bytes)} limit for one turn",
                    )
                )
                continue

            try:
                data = await attachment.read()
            except Exception as e:
                self.logger.exception("Attachment download failed", filename=filename, error=e)
                batch.skipped.append(SkippedAttachment(filename=filename, reason="download failed"))
                continue

            if used_bytes + len(data) > self._max_total_bytes:
                batch.skipped.append(
                    SkippedAttachment(
                        filename=filename,
                        reason=f"larger than the {_limit_label(self._max_total_bytes)} limit for one turn",
                    )
                )
                continue
            used_bytes += len(data)

            if kind == "image":
                self._add_image(batch, filename, data)
            else:
                text_budget = self._add_text(batch, filename, data, text_budget)

        return batch

    def _add_image(self, batch: AttachmentBatch, filename: str, data: bytes) -> None:
        prepared = _prepare_image(data, self._max_image_bytes, self._max_image_side)
        if isinstance(prepared, str):
            batch.skipped.append(SkippedAttachment(filename=filename, reason=prepared))
            return
        image_data, mime_type = prepared
        batch.images.append(AttachedImage(filename=filename, mime_type=mime_type, data=image_data))

    def _add_text(self, batch: AttachmentBatch, filename: str, data: bytes, budget: int) -> int:
        if b"\x00" in data[:8192]:
            batch.skipped.append(SkippedAttachment(filename=filename, reason="looks like a binary file"))
            return budget
        text = data.decode("utf-8", errors="replace")
        if not text.strip():
            batch.skipped.append(SkippedAttachment(filename=filename, reason="file is empty"))
            return budget
        total_chars = len(text)
        allowed = min(self._max_text_chars, budget)
        if allowed <= 0:
            batch.skipped.append(SkippedAttachment(filename=filename, reason="text limit reached for this turn"))
            return budget
        truncated = total_chars > allowed
        if truncated:
            text = text[:allowed]
        batch.texts.append(
            AttachedText(
                filename=filename,
                content=text,
                total_chars=total_chars,
                truncated=truncated,
            )
        )
        return budget - len(text)
