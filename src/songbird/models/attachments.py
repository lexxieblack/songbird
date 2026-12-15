"""Inbound attachments as prompt text plus inline images for the model."""

from xml.sax.saxutils import quoteattr

from pydantic import BaseModel, Field

from songbird.models.llm import LLMInlineImage


def _one_line(filename: str) -> str:
    return filename.replace("\r", " ").replace("\n", " ")


class AttachedText(BaseModel):
    filename: str
    content: str
    total_chars: int
    truncated: bool = False


class AttachedImage(BaseModel):
    filename: str
    mime_type: str
    data: bytes


class SkippedAttachment(BaseModel):
    filename: str
    reason: str


class AttachmentBatch(BaseModel):
    """Everything read from one turn's uploads; renders the prompt and history marker."""

    texts: list[AttachedText] = Field(default_factory=list)
    images: list[AttachedImage] = Field(default_factory=list)
    skipped: list[SkippedAttachment] = Field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not (self.texts or self.images or self.skipped)

    @property
    def filenames(self) -> list[str]:
        return [
            *(text.filename for text in self.texts),
            *(image.filename for image in self.images),
            *(skipped.filename for skipped in self.skipped),
        ]

    @property
    def inline_images(self) -> list[LLMInlineImage]:
        return [LLMInlineImage(mime_type=image.mime_type, data=image.data) for image in self.images]

    @property
    def history_marker(self) -> str:
        names = self.filenames
        return f"[attached: {', '.join(_one_line(name) for name in names)}]" if names else ""

    def prompt_block(self) -> str:
        blocks: list[str] = []
        for image in self.images:
            blocks.append(f"[attached image: {_one_line(image.filename)}]")
        for text in self.texts:
            header = f'<attached_file name={quoteattr(text.filename)} chars="{len(text.content)}">'
            body = text.content
            if text.truncated:
                body += f"\n[truncated: {len(text.content)} of {text.total_chars} characters]"
            blocks.append(f"{header}\n{body}\n</attached_file>")
        for skipped in self.skipped:
            blocks.append(f"[attachment not read: {_one_line(skipped.filename)}: {skipped.reason}]")
        return "\n\n".join(blocks)
