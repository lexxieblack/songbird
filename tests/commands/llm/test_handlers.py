from typing import Any, cast

from songbird.commands.llm.handler import LLMHandler
from songbird.utils.prompts import load_prompt
from tests.support.llm import FakeLLMService


def _handler(llm: FakeLLMService, system_prompt_path: str = "quickchat.md", **results: Any) -> LLMHandler:
    return LLMHandler(cast(Any, llm), system_prompt_path, **results)


async def test_blank_message_is_rejected() -> None:
    llm = FakeLLMService()
    handler = _handler(llm)

    result = await handler.generate("  ")

    assert result is not None
    assert result.text == "Error: no text provided"
    assert llm.requests == []


async def test_blank_result_can_be_none() -> None:
    llm = FakeLLMService()
    handler = _handler(llm, "summary.md", empty_result=None)

    assert await handler.generate("   ") is None
    assert llm.requests == []


async def test_uses_configured_prompt() -> None:
    llm = FakeLLMService("answer")
    handler = _handler(llm)

    result = await handler.generate("question")

    assert result is not None
    assert result.text == "answer"
    assert llm.requests[0].user_prompt == "question"
    assert llm.requests[0].system_prompt == load_prompt("quickchat.md")
    assert llm.requests[0].search_enabled is True


async def test_search_can_be_disabled() -> None:
    llm = FakeLLMService("answer")
    handler = _handler(llm, "summary.md", search_enabled=False)

    await handler.generate("hello")

    assert llm.requests[0].search_enabled is False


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
