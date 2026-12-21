from typing import Any, cast

import pytest

from songbird.commands.llm.handler import LLMHandler
from songbird.models.attachments import AttachedImage, AttachedText, AttachmentBatch
from songbird.utils.prompts import load_prompt
from tests.support.llm import FakeLLMService


def _handler(llm: FakeLLMService, system_prompt_path: str = "quickchat.md", **results: Any) -> LLMHandler:
    return LLMHandler(cast(Any, llm), system_prompt_path, **results)


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        ({}, "Error: no text provided"),
        ({"empty_result": None}, None),
    ],
)
async def test_blank_message_returns_configured_result(results: dict[str, Any], expected: str | None) -> None:
    llm = FakeLLMService()
    handler = _handler(llm, **results)

    result = await handler.generate("  ")

    assert (result.text if result is not None else None) == expected
    assert llm.requests == []


@pytest.mark.parametrize("search_enabled", [True, False])
async def test_forwards_request_fields(search_enabled: bool) -> None:
    llm = FakeLLMService("answer")
    handler = _handler(llm, search_enabled=search_enabled)

    result = await handler.generate("question")

    assert result is not None
    assert result.text == "answer"
    assert llm.requests[0].user_prompt == "question"
    assert llm.requests[0].system_prompt == load_prompt("quickchat.md")
    assert llm.requests[0].search_enabled is search_enabled


async def test_uses_non_default_prompt_path() -> None:
    llm = FakeLLMService("answer")
    handler = _handler(llm, "summary.md")

    await handler.generate("question")

    assert llm.requests[0].system_prompt == load_prompt("summary.md")


async def test_reports_llm_failure() -> None:
    llm = FakeLLMService()
    llm.error = RuntimeError("down")
    handler = _handler(llm)

    result = await handler.generate("question")

    assert result is not None
    assert result.text == "Error: failed to generate response"


async def test_error_result_is_configurable() -> None:
    llm = FakeLLMService()
    llm.error = RuntimeError("down")
    handler = _handler(llm, "summary.md", error_result="Error: failed to generate summary")

    result = await handler.generate("hello")

    assert result is not None
    assert result.text == "Error: failed to generate summary"


async def test_attachment_only_prompt_is_forwarded_with_images() -> None:
    llm = FakeLLMService("answer")
    handler = _handler(llm)
    batch = AttachmentBatch(
        texts=[AttachedText(filename="notes.txt", content="hello file", total_chars=10)],
        images=[AttachedImage(filename="cat.png", mime_type="image/png", data=b"png-bytes")],
    )

    result = await handler.generate("  ", attachments=batch)

    assert result is not None
    assert result.text == "answer"
    request = llm.requests[0]
    assert "hello file" in request.user_prompt
    assert "[attached image: cat.png]" in request.user_prompt
    assert [(image.mime_type, image.data) for image in request.images] == [("image/png", b"png-bytes")]


async def test_blank_message_with_an_empty_batch_still_returns_empty_result() -> None:
    llm = FakeLLMService()
    handler = _handler(llm)

    result = await handler.generate("  ", attachments=AttachmentBatch())

    assert result is not None
    assert result.text == "Error: no text provided"
    assert llm.requests == []
