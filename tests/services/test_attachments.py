"""Inbound attachment loading: classification, limits, decoding, and prompt rendering."""

import io
import struct
import zlib
from typing import Any

from PIL import Image

from songbird.config import LLMSettings
from songbird.services.attachments import AttachmentLoader


class FakeAttachment:
    def __init__(
        self,
        filename: str,
        data: bytes = b"",
        content_type: str | None = None,
        *,
        size: int | None = None,
        error: Exception | None = None,
    ) -> None:
        self.filename = filename
        self._data = data
        self.content_type = content_type
        self.size = len(data) if size is None else size
        self.error = error
        self.reads = 0

    async def read(self) -> bytes:
        self.reads += 1
        if self.error is not None:
            raise self.error
        return self._data


def _loader(**overrides: Any) -> AttachmentLoader:
    values: dict[str, Any] = {"api_key": "test"}
    values.update(overrides)
    return AttachmentLoader(LLMSettings(**values))


def _image_bytes(fmt: str = "PNG", size: tuple[int, int] = (16, 16)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color=(200, 30, 40)).save(buffer, format=fmt)
    return buffer.getvalue()


async def test_text_and_image_are_loaded_and_rendered() -> None:
    loader = _loader()
    attachment_text = FakeAttachment("notes.txt", b"hello there", "text/plain")
    attachment_image = FakeAttachment("cat.png", _image_bytes(), "image/png")

    batch = await loader.load([attachment_text, attachment_image])

    assert batch.is_empty is False
    assert [text.filename for text in batch.texts] == ["notes.txt"]
    assert batch.texts[0].content == "hello there"
    assert batch.texts[0].truncated is False
    assert [image.filename for image in batch.images] == ["cat.png"]
    assert batch.images[0].mime_type == "image/png"
    assert batch.inline_images[0].data == batch.images[0].data
    assert batch.history_marker == "[attached: notes.txt, cat.png]"
    block = batch.prompt_block()
    assert '<attached_file name="notes.txt" chars="11">\nhello there\n</attached_file>' in block
    assert "[attached image: cat.png]" in block


async def test_text_is_truncated_and_marked() -> None:
    loader = _loader(attachments_max_text_chars=5)

    batch = await loader.load([FakeAttachment("long.txt", b"abcdefgh", "text/plain")])

    assert batch.texts[0].content == "abcde"
    assert batch.texts[0].total_chars == 8
    assert batch.texts[0].truncated is True
    assert "[truncated: 5 of 8 characters]" in batch.prompt_block()


async def test_total_text_budget_stops_later_files() -> None:
    loader = _loader(attachments_max_text_chars=4, attachments_max_text_total_chars=4)

    batch = await loader.load(
        [
            FakeAttachment("a.txt", b"abcd", "text/plain"),
            FakeAttachment("b.txt", b"efgh", "text/plain"),
        ]
    )

    assert [text.filename for text in batch.texts] == ["a.txt"]
    assert batch.skipped[0].filename == "b.txt"
    assert "text limit" in batch.skipped[0].reason


async def test_binary_and_unsupported_files_are_skipped() -> None:
    loader = _loader()
    binary = FakeAttachment("data.txt", b"abc\x00def", "text/plain")
    unsupported = FakeAttachment("archive.zip", b"PK", "application/zip")

    batch = await loader.load([binary, unsupported])

    assert batch.texts == []
    assert [(item.filename, item.reason) for item in batch.skipped] == [
        ("data.txt", "looks like a binary file"),
        ("archive.zip", "unsupported file type (only text files and images are read)"),
    ]
    assert "[attachment not read: archive.zip:" in batch.prompt_block()


async def test_extra_files_beyond_the_limit_are_not_read() -> None:
    loader = _loader(attachments_max_per_turn=1)
    first = FakeAttachment("one.txt", b"one", "text/plain")
    second = FakeAttachment("two.txt", b"two", "text/plain")

    batch = await loader.load([first, second])

    assert [text.filename for text in batch.texts] == ["one.txt"]
    assert batch.skipped[0].filename == "two.txt"
    assert second.reads == 0


async def test_image_that_cannot_be_reduced_is_skipped() -> None:
    loader = _loader(attachments_max_image_bytes=10)

    batch = await loader.load([FakeAttachment("big.png", _image_bytes(), "image/png")])

    assert batch.images == []
    assert "could not be reduced" in batch.skipped[0].reason


async def test_download_failure_is_skipped() -> None:
    loader = _loader()

    batch = await loader.load([FakeAttachment("notes.txt", content_type="text/plain", error=RuntimeError("boom"))])

    assert batch.skipped[0].reason == "download failed"


async def test_disabled_loader_reads_nothing() -> None:
    loader = _loader(attachments_enabled=False)
    attachment = FakeAttachment("notes.txt", b"hello", "text/plain")

    batch = await loader.load([attachment])

    assert batch.is_empty is True
    assert attachment.reads == 0


async def test_unreadable_image_is_skipped() -> None:
    loader = _loader()

    batch = await loader.load([FakeAttachment("fake.png", b"not an image", "image/png")])

    assert batch.images == []
    assert batch.skipped[0].reason == "not an image I can read"


async def test_image_is_transcoded_to_fit_the_limit() -> None:
    loader = _loader(attachments_max_image_bytes=8_000)
    pattern = Image.new("RGB", (1200, 1200))
    pattern.putdata([(x // 5 % 256, y // 5 % 256, (x + y) // 10 % 256) for y in range(1200) for x in range(1200)])
    buffer = io.BytesIO()
    pattern.save(buffer, format="PNG")
    data = buffer.getvalue()
    assert len(data) > 8_000

    batch = await loader.load([FakeAttachment("pattern.png", data, "image/png")])

    assert len(batch.images) == 1
    assert len(batch.images[0].data) <= 8_000
    assert batch.images[0].mime_type in {"image/png", "image/jpeg"}


async def test_bmp_image_is_converted_to_a_native_format() -> None:
    loader = _loader()

    batch = await loader.load([FakeAttachment("old.bmp", _image_bytes("BMP"), "image/bmp")])

    assert batch.images[0].mime_type == "image/jpeg"


async def test_wide_image_is_scaled_down_to_the_max_side() -> None:
    loader = _loader(attachments_max_image_side=64)
    buffer = io.BytesIO()
    Image.new("RGB", (400, 100), color=(10, 20, 30)).save(buffer, format="PNG")
    data = buffer.getvalue()
    assert len(data) <= 8_000_000

    batch = await loader.load([FakeAttachment("wide.png", data, "image/png")])

    assert len(batch.images) == 1
    with Image.open(io.BytesIO(batch.images[0].data)) as image:
        assert max(image.size) == 64


async def test_monstrous_pixel_count_is_rejected_before_decoding() -> None:
    loader = _loader()

    batch = await loader.load([FakeAttachment("bomb.png", _png_with_dimensions(8000, 8000), "image/png")])

    assert batch.images == []
    assert batch.skipped[0].reason == "image is too large to read"


def _png_with_dimensions(width: int, height: int) -> bytes:
    data = _image_bytes()
    ihdr = struct.pack(">II", width, height) + data[24:29]
    crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF)
    return data[:16] + ihdr + crc + data[33:]
