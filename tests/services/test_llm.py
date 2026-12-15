from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest
from google.genai.types import Content, FunctionDeclaration, Part

from songbird.config import Settings
from songbird.models.llm import LLMContextMessage, LLMInlineImage, LLMRequest
from songbird.services.llm import CombinedToolset, LLMService


def _message(role: str, content: str) -> LLMContextMessage:
    return LLMContextMessage(role=role, content=content)


def _service(settings: Settings, handler: Any) -> LLMService:
    service = LLMService(settings)
    # Swapping the Google client is the only seam; everything below it is service logic.
    service._client = cast(Any, SimpleNamespace(models=SimpleNamespace(generate_content=handler)))  # noqa: SLF001
    return service


async def test_call_builds_context_and_config(settings: Settings) -> None:
    calls: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        calls.append(kwargs)
        return SimpleNamespace(text="answer")

    service = _service(settings, handler)
    request = LLMRequest(
        system_prompt="system",
        user_prompt="hello",
        context_messages=[_message("user", "earlier"), _message("model", "reply")],
    )

    assert (await service.call(request)).text == "answer"

    sent = calls[0]
    assert sent["model"] == settings.llm.model
    assert [part.text for content in sent["contents"] for part in content.parts] == ["earlier", "reply", "hello"]
    assert [content.role for content in sent["contents"]] == ["user", "model", "user"]
    assert sent["config"].system_instruction == "system"
    assert sent["config"].tools[0].google_search is not None
    assert sent["config"].tool_config is None


def test_build_messages_repairs_broken_history(settings: Settings) -> None:
    service = LLMService(settings)

    orphaned = LLMRequest(
        system_prompt="system",
        user_prompt="now",
        context_messages=[
            _message("model", "orphan"),
            _message("user", "a"),
            _message("user", "b"),
            _message("model", "c"),
            _message("model", "d"),
        ],
    )
    contents = service._build_messages(orphaned)
    assert [content.role for content in contents] == ["user", "model", "user"]
    assert [[part.text for part in content.parts or []] for content in contents] == [["a", "b"], ["c", "d"], ["now"]]

    trailing_user = LLMRequest(
        system_prompt="system",
        user_prompt="now",
        context_messages=[_message("user", "a"), _message("model", "b"), _message("user", "c")],
    )
    contents = service._build_messages(trailing_user)
    assert [content.role for content in contents] == ["user", "model", "user"]
    assert [[part.text for part in content.parts or []] for content in contents] == [["a"], ["b"], ["c", "now"]]


def test_build_messages_appends_inline_images_to_the_user_turn(settings: Settings) -> None:
    service = LLMService(settings)
    request = LLMRequest(
        user_prompt="what is this?",
        images=[LLMInlineImage(mime_type="image/png", data=b"png-bytes")],
    )

    contents = service._build_messages(request)

    assert len(contents) == 1
    assert contents[0].role == "user"
    parts = contents[0].parts or []
    assert parts[0].text == "what is this?"
    assert parts[1].inline_data is not None
    assert parts[1].inline_data.mime_type == "image/png"
    assert parts[1].inline_data.data == b"png-bytes"


async def test_quota_fallback_drops_images_and_notes_it(settings: Settings) -> None:
    seen: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs)
        if kwargs["model"] == settings.llm.model:
            raise RuntimeError("429 quota exceeded")
        return SimpleNamespace(text="can't see images")

    service = _service(settings, handler)
    request = LLMRequest(
        user_prompt="what is this?",
        images=[LLMInlineImage(mime_type="image/png", data=b"png-bytes")],
    )

    result = await service.call(request)

    assert result.text == "can't see images"
    primary_parts = [part for content in seen[0]["contents"] for part in content.parts or []]
    fallback_parts = [part for content in seen[1]["contents"] for part in content.parts or []]
    assert any(part.inline_data is not None for part in primary_parts)
    assert not any(part.inline_data is not None for part in fallback_parts)
    assert any(part.text and "image unavailable" in part.text for part in fallback_parts)


async def test_empty_response_becomes_empty_string(settings: Settings) -> None:
    def _make_namespace(**_kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(text="")

    service = _service(settings, _make_namespace)

    assert (await service.call(LLMRequest(user_prompt="hi"))).text == ""


async def test_quota_error_falls_back_and_keeps_using_fallback(settings: Settings) -> None:
    seen: list[str] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs["model"])
        if kwargs["model"] == settings.llm.model:
            raise RuntimeError("429 quota exceeded")
        return SimpleNamespace(text="fallback answer")

    service = _service(settings, handler)

    assert (await service.call(LLMRequest(user_prompt="one"))).text == "fallback answer"
    assert (await service.call(LLMRequest(user_prompt="two"))).text == "fallback answer"

    assert seen == [settings.llm.model, settings.llm.fallback_model, settings.llm.fallback_model]
    assert service._primary_blocked_until is not None  # noqa: SLF001


async def test_non_quota_error_propagates(settings: Settings) -> None:
    service = _service(settings, _raise(RuntimeError("bad request")))

    with pytest.raises(RuntimeError, match="bad request"):
        await service.call(LLMRequest(user_prompt="hi"))


async def test_quota_error_on_fallback_propagates(settings: Settings) -> None:
    service = _service(settings, _raise(RuntimeError("quota exceeded")))
    service._primary_blocked_until = datetime.now(UTC) + timedelta(hours=1)  # noqa: SLF001

    with pytest.raises(RuntimeError, match="quota exceeded"):
        await service.call(LLMRequest(user_prompt="hi"))


async def test_primary_is_retried_after_the_block_expires(settings: Settings) -> None:
    models: list[str] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        models.append(kwargs["model"])
        return SimpleNamespace(text="ok")

    service = _service(settings, handler)
    service._primary_blocked_until = datetime.now(UTC) - timedelta(seconds=1)  # noqa: SLF001

    assert (await service.call(LLMRequest(user_prompt="hi"))).text == "ok"

    assert models == [settings.llm.model]
    assert service._primary_blocked_until is None  # noqa: SLF001


class _CodedError(Exception):
    code = 429


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_CodedError("anything"), True),
        (RuntimeError("RESOURCE EXHAUSTED"), True),
        (RuntimeError("quota exceeded"), True),
        (RuntimeError("rate limit hit"), True),
        (RuntimeError("failed to generate content"), False),
        (RuntimeError("bad request"), False),
    ],
)
def test_quota_error_detection(error: Exception, expected: bool) -> None:
    assert LLMService._is_quota_error(error) is expected  # noqa: SLF001


def _raise(error: Exception) -> Any:
    def handler(**_kwargs: Any) -> SimpleNamespace:
        raise error

    return handler


class _Toolset:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.error = error

    @property
    def declarations(self) -> list[Any]:
        return [FunctionDeclaration(name="save_memory", description="save")]

    async def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if self.error is not None:
            raise self.error
        self.calls.append((name, args))
        return {"status": "saved", "id": 1}


def _tool_response(index: int) -> SimpleNamespace:
    return SimpleNamespace(
        function_calls=[SimpleNamespace(name="save_memory", args={"content": f"fact {index}"}, id=f"call-{index}")],
        candidates=[SimpleNamespace(content=Content(role="model", parts=[Part(text="")]))],
        text=None,
    )


async def test_tool_call_runs_and_feeds_the_result_back(settings: Settings) -> None:
    responses = [
        SimpleNamespace(
            function_calls=[SimpleNamespace(name="save_memory", args={"content": "likes tea"}, id="call-1")],
            candidates=[SimpleNamespace(content=Content(role="model", parts=[Part(text="")]))],
            text=None,
        ),
        SimpleNamespace(function_calls=None, candidates=[], text="remembered"),
    ]
    seen: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs)
        return responses.pop(0)

    toolset = _Toolset()
    service = _service(settings, handler)

    assert (await service.call(LLMRequest(user_prompt="hi"), toolset=toolset)).text == "remembered"

    assert toolset.calls == [("save_memory", {"content": "likes tea"})]
    assert len(seen) == 2
    assert seen[0]["config"].tools[0].google_search is not None
    assert seen[0]["config"].tools[1].function_declarations is not None
    assert seen[0]["config"].tool_config.include_server_side_tool_invocations is True
    assert seen[1]["contents"][-1].parts[0].function_response is not None


async def test_third_round_tool_call_is_executed_before_the_final_answer(settings: Settings) -> None:
    responses = [
        _tool_response(1),
        _tool_response(2),
        _tool_response(3),
        SimpleNamespace(function_calls=None, candidates=[], text="done"),
    ]
    seen: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs)
        return responses.pop(0)

    toolset = _Toolset()
    service = _service(settings, handler)

    assert (await service.call(LLMRequest(user_prompt="hi"), toolset=toolset)).text == "done"

    assert [args["content"] for _name, args in toolset.calls] == ["fact 1", "fact 2", "fact 3"]
    assert len(seen) == 4


async def test_tool_exception_is_fed_back_to_the_model(settings: Settings) -> None:
    responses = [
        _tool_response(1),
        SimpleNamespace(function_calls=None, candidates=[], text="recovered"),
    ]
    seen: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs)
        return responses.pop(0)

    toolset = _Toolset(error=RuntimeError("memory down"))
    service = _service(settings, handler)

    assert (await service.call(LLMRequest(user_prompt="hi"), toolset=toolset)).text == "recovered"

    function_response = seen[1]["contents"][-1].parts[0].function_response
    assert function_response.response == {"error": "tool_failed", "message": "memory down"}


async def test_tool_loop_stops_after_three_rounds(settings: Settings) -> None:
    responses = [
        _tool_response(1),
        _tool_response(2),
        _tool_response(3),
        SimpleNamespace(
            function_calls=[SimpleNamespace(name="save_memory", args={"content": "four"}, id="call-4")],
            candidates=[SimpleNamespace(content=Content(role="model", parts=[Part(text="")]))],
            text="limit reached",
        ),
    ]
    seen: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs)
        return responses.pop(0)

    toolset = _Toolset()
    service = _service(settings, handler)

    assert (await service.call(LLMRequest(user_prompt="hi"), toolset=toolset)).text == "limit reached"

    assert len(seen) == 4
    assert [args["content"] for _name, args in toolset.calls] == ["fact 1", "fact 2", "fact 3"]


async def test_search_plus_tools_retries_without_search(settings: Settings) -> None:
    seen: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs)
        if len(kwargs["config"].tools) == 2:
            raise RuntimeError("preview combination rejected")
        return SimpleNamespace(function_calls=None, candidates=[], text="answer")

    service = _service(settings, handler)

    assert (await service.call(LLMRequest(user_prompt="hi"), toolset=_Toolset())).text == "answer"

    assert len(seen) == 2
    assert len(seen[0]["config"].tools) == 2
    assert seen[0]["config"].tool_config.include_server_side_tool_invocations is True
    assert len(seen[1]["config"].tools) == 1
    assert seen[1]["config"].tool_config is None
    assert seen[1]["config"].tools[0].function_declarations is not None


def _candidate(*, chunks: list[Any] | None = None, urls: list[Any] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        grounding_metadata=SimpleNamespace(grounding_chunks=chunks or []),
        url_context_metadata=SimpleNamespace(url_metadata=urls or []),
    )


async def test_url_context_is_attached_when_the_prompt_has_a_link(settings: Settings) -> None:
    seen: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs)
        return SimpleNamespace(text="answer", candidates=[])

    service = _service(settings, handler)

    await service.call(LLMRequest(user_prompt="read https://example.com/page"))

    assert any(tool.url_context is not None for tool in seen[0]["config"].tools)


async def test_url_context_is_not_attached_without_a_link(settings: Settings) -> None:
    seen: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs)
        return SimpleNamespace(text="answer", candidates=[])

    service = _service(settings, handler)

    await service.call(LLMRequest(user_prompt="hello"))

    assert all(tool.url_context is None for tool in seen[0]["config"].tools)


async def test_fallback_model_drops_url_context(settings: Settings) -> None:
    seen: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> SimpleNamespace:
        seen.append(kwargs)
        if kwargs["model"] == settings.llm.model:
            raise RuntimeError("429 quota exceeded")
        return SimpleNamespace(text="fallback answer", candidates=[])

    service = _service(settings, handler)

    result = await service.call(LLMRequest(user_prompt="read https://example.com"))

    assert result.text == "fallback answer"
    assert not seen[-1]["config"].tools


async def test_sources_are_collected_and_deduped(settings: Settings) -> None:
    candidate = _candidate(
        chunks=[SimpleNamespace(web=SimpleNamespace(uri="https://a.example/x", title="A"))],
        urls=[
            SimpleNamespace(retrieved_url="https://b.example", url_retrieval_status="URL_RETRIEVAL_STATUS_SUCCESS"),
            SimpleNamespace(retrieved_url="https://bad.example", url_retrieval_status="URL_RETRIEVAL_STATUS_ERROR"),
            SimpleNamespace(retrieved_url="https://a.example/x", url_retrieval_status="URL_RETRIEVAL_STATUS_SUCCESS"),
        ],
    )
    service = _service(settings, lambda **_: SimpleNamespace(text="answer", candidates=[candidate]))

    result = await service.call(LLMRequest(user_prompt="read https://b.example"))

    assert [source.url for source in result.sources] == ["https://a.example/x", "https://b.example"]
    assert result.failed_urls == ["https://bad.example"]
    assert result.urls_requested is True
    assert result.url_context_attempted is True
    assert result.urls_read is True


async def test_all_url_failures_leave_urls_read_false(settings: Settings) -> None:
    candidate = _candidate(
        urls=[
            SimpleNamespace(retrieved_url="https://bad.example", url_retrieval_status="URL_RETRIEVAL_STATUS_ERROR"),
        ]
    )
    service = _service(settings, lambda **_: SimpleNamespace(text="guess", candidates=[candidate]))

    result = await service.call(LLMRequest(user_prompt="read https://bad.example"))

    assert result.urls_requested is True
    assert result.url_context_attempted is True
    assert result.urls_read is False
    assert result.failed_urls == ["https://bad.example"]


class _Tool:
    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[tuple[str, dict[str, Any]]] = []

    @property
    def declarations(self) -> list[FunctionDeclaration]:
        return [FunctionDeclaration(name=self.name, description="test tool")]

    async def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, args))
        return {"tool": self.name}


async def test_combined_toolset_concatenates_and_routes() -> None:
    memory = _Tool("save_memory")
    files = _Tool("attach_files")
    combined = CombinedToolset(memory, files)

    assert [declaration.name for declaration in combined.declarations] == ["save_memory", "attach_files"]
    assert await combined.execute("attach_files", {"files": []}) == {"tool": "attach_files"}
    assert files.calls == [("attach_files", {"files": []})]
    assert memory.calls == []


async def test_combined_toolset_rejects_an_unknown_tool() -> None:
    result = await CombinedToolset(_Tool("save_memory")).execute("attach_files", {})

    assert result["error"] == "unknown_tool"


def test_combined_toolset_rejects_duplicate_names() -> None:
    with pytest.raises(ValueError):
        CombinedToolset(_Tool("attach_files"), _Tool("attach_files"))
