"""Function declaration the chat model uses to attach text files to its reply."""

import re
from typing import Any

from google.genai.types import FunctionDeclaration, Schema, Type

from songbird.models.conversation import ChatAttachment
from songbird.utils.text import strip_code_fence

_MAX_FILENAME_LENGTH = 80
_UNSAFE_FILENAME_CHARS = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')


def _safe_filename(raw: str, fallback: str) -> str:
    """Keep one filesystem-safe segment; Discord renders the name to the user."""
    name = raw.replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = _UNSAFE_FILENAME_CHARS.sub("", name).strip()
    if name in {"", ".", ".."}:
        return fallback
    name = name[:_MAX_FILENAME_LENGTH].rstrip(" .")
    if not name:
        return fallback
    if "." not in name:
        name = f"{name}.txt"
    return name


def _unique_names(files: list[ChatAttachment]) -> list[ChatAttachment]:
    used: set[str] = set()
    result: list[ChatAttachment] = []
    for file in files:
        stem, dot, extension = file.filename.rpartition(".")
        name = file.filename
        counter = 2
        while name.lower() in used:
            name = f"{stem}-{counter}.{extension}" if dot else f"{name}-{counter}"
            counter += 1
        used.add(name.lower())
        result.append(ChatAttachment(filename=name, content=file.content))
    return result


class FileToolset:
    """One chat turn's attachment tools, with a single call allowed per turn."""

    def __init__(self, *, max_files: int, max_chars: int) -> None:
        self._max_files = max_files
        self._max_chars = max_chars
        self._attachments: list[ChatAttachment] = []
        self._called = False

    @property
    def declarations(self) -> list[FunctionDeclaration]:
        return [
            FunctionDeclaration(
                name="attach_files",
                description=(
                    "Attach one or more UTF-8 text files to your reply. Use this for scripts, configs, "
                    "datasets (CSV, JSON), logs, documents, or any content the user will want to save — "
                    "roughly anything longer than 20 lines or 800 characters. Do not paste the same content "
                    "into the message. After attaching, reply with a short TL;DR of one or two sentences: "
                    "what the file does, how to run or use it, and its filename. Short snippets stay inline. "
                    "Only one call is allowed per turn."
                ),
                parameters=Schema(
                    type=Type.OBJECT,
                    properties={
                        "files": Schema(
                            type=Type.ARRAY,
                            description=(f"Between 1 and {self._max_files} files, {self._max_chars} characters in total."),
                            items=Schema(
                                type=Type.OBJECT,
                                properties={
                                    "filename": Schema(
                                        type=Type.STRING,
                                        description="A short name with a real extension, e.g. backup.sh or notes.md.",
                                    ),
                                    "content": Schema(
                                        type=Type.STRING,
                                        description=("The raw UTF-8 file body. Do not wrap it in Markdown code fences."),
                                    ),
                                },
                                required=["filename", "content"],
                            ),
                        )
                    },
                    required=["files"],
                ),
            )
        ]

    @property
    def attachments(self) -> list[ChatAttachment]:
        return list(self._attachments)

    async def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name != "attach_files":
            return {"error": "unknown_tool", "message": f"Unknown file tool: {name}"}
        if self._called:
            return {"error": "attachment_limit", "message": "Only one call to attach_files is allowed per turn."}

        raw_files = args.get("files")
        if not isinstance(raw_files, list) or not raw_files:
            return {"error": "invalid_files", "message": "files must be a non-empty array."}
        if len(raw_files) > self._max_files:
            return {
                "error": "too_many_files",
                "message": f"At most {self._max_files} files can be attached per turn.",
            }

        pending: list[ChatAttachment] = []
        total_chars = 0
        for index, entry in enumerate(raw_files, start=1):
            if not isinstance(entry, dict):
                return {"error": "invalid_files", "message": "Each file needs a filename and content."}
            content = entry.get("content")
            if not isinstance(content, str) or not content.strip():
                return {"error": "empty_content", "message": f"File {index} has no content."}
            # Models sometimes wrap the body in a fence; the file should hold the code, not the markers.
            content = strip_code_fence(content)
            if not content.strip():
                return {"error": "empty_content", "message": f"File {index} has no content."}
            total_chars += len(content)
            if total_chars > self._max_chars:
                return {
                    "error": "too_large",
                    "message": f"Attachments are limited to {self._max_chars} characters per turn.",
                }
            pending.append(
                ChatAttachment(
                    filename=_safe_filename(str(entry.get("filename") or ""), f"file{index}.txt"),
                    content=content,
                )
            )

        self._called = True
        self._attachments = _unique_names(pending)
        return {
            "status": "attached",
            "files": [{"filename": file.filename, "chars": len(file.content)} for file in self._attachments],
            "next": (
                "Now reply with a one- or two-sentence TL;DR of what the file does and how to use it. Do not paste its content."
            ),
        }
