"""LLM fakes: the service seam callers use, and the Google client seam beneath it."""

from types import SimpleNamespace
from typing import Any

import pytest

from songbird.models.llm import LLMRequest, LLMResult, LLMSource


class FakeLLMService:
    def __init__(self, *responses: str) -> None:
        self._responses = list(responses)
        self.requests: list[LLMRequest] = []
        self.toolsets: list[object | None] = []
        self.sources: list[LLMSource] = []
        self.tool_calls: list[tuple[str, dict[str, Any]]] = []
        self.error: Exception | None = None

    async def call(self, request: LLMRequest, *, toolset: object | None = None) -> LLMResult:
        self.requests.append(request)
        self.toolsets.append(toolset)
        if self.error is not None:
            raise self.error
        for name, args in self.tool_calls:
            execute = getattr(toolset, "execute", None)
            if execute is not None:
                await execute(name, args)
        text = self._responses.pop(0) if self._responses else ""
        return LLMResult(text=text, sources=self.sources)


def llm_response(text: str) -> SimpleNamespace:
    return SimpleNamespace(text=text)


@pytest.fixture
def fake_llm() -> FakeLLMService:
    return FakeLLMService("fake response")


@pytest.fixture
def fake_genai_client(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    def generate_content(**_kwargs: object) -> SimpleNamespace:
        return llm_response("fake response")

    def make_client(**_kwargs: object) -> SimpleNamespace:
        return client

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content), close=lambda: None)
    monkeypatch.setattr("songbird.services.llm.Client", make_client)
    return client
