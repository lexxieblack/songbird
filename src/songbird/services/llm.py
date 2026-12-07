import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from google.genai import Client
from google.genai.types import (
    Content,
    FunctionDeclaration,
    GenerateContentConfig,
    GoogleSearch,
    HttpOptions,
    HttpRetryOptions,
    Part,
    Tool,
    ToolConfig,
)
from structlog import BoundLogger

from songbird.models.llm import LLMRequest
from songbird.utils.logging import get_logger

if TYPE_CHECKING:
    from songbird.config import Settings

# Gemini's 429s are usually per-minute limits, so the primary is retried soon instead of being parked until midnight.
_PRIMARY_BLOCK_SECONDS = 300
_MAX_TOOL_ROUNDS = 3


class LLMToolset(Protocol):
    """A chat-scoped set of function declarations and their async executor."""

    @property
    def declarations(self) -> list[FunctionDeclaration]: ...

    async def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]: ...


class LLMService:
    def __init__(
        self,
        settings: "Settings",
        logger: BoundLogger | None = None,
    ) -> None:
        self._model = settings.llm.model
        self._fallback_model = settings.llm.fallback_model
        self._primary_blocked_until: datetime | None = None
        retry = settings.llm.retry
        self._client = Client(
            api_key=settings.llm.api_key,
            http_options=HttpOptions(
                api_version="v1beta",  # system_instruction and google_search are not available on v1
                retry_options=HttpRetryOptions(
                    attempts=retry.max_attempts,
                    initial_delay=retry.initial_delay,
                    max_delay=retry.max_delay,
                ),
                timeout=120000,  # 2 minutes in milliseconds
            ),
        )
        self.logger = logger or get_logger(__name__)

    async def close(self) -> None:
        self._client.close()

    async def call(self, request: LLMRequest, *, toolset: LLMToolset | None = None) -> str:
        messages = self._build_messages(request)
        return await self._call_llm(
            request.system_prompt,
            messages,
            search_enabled=request.search_enabled,
            toolset=toolset,
        )

    def _primary_blocked(self) -> bool:
        if self._primary_blocked_until is None:
            return False
        if datetime.now(UTC) >= self._primary_blocked_until:
            self._primary_blocked_until = None
            return False
        return True

    @staticmethod
    def _is_quota_error(e: Exception) -> bool:
        code = getattr(e, "code", None)
        if code == 429:
            return True
        msg = str(e).lower()
        return "quota" in msg or "exhausted" in msg or "rate limit" in msg or "rate_limit" in msg

    def _build_config(
        self,
        system_prompt: str | None = None,
        *,
        search_enabled: bool = True,
        toolset: LLMToolset | None = None,
    ) -> GenerateContentConfig:
        tools: list[Any] = []
        if search_enabled:
            tools.append(Tool(google_search=GoogleSearch()))
        if toolset is not None:
            tools.append(Tool(function_declarations=toolset.declarations))

        # Built-in search and custom functions only combine when this flag is on; without it
        # Gemini rejects the request with INVALID_ARGUMENT.
        tool_config = ToolConfig(include_server_side_tool_invocations=True) if search_enabled and toolset is not None else None

        return GenerateContentConfig(
            system_instruction=system_prompt,
            # thinking_config=ThinkingConfig(thinking_level=ThinkingLevel.LOW),
            tools=tools or None,
            tool_config=tool_config,
        )

    async def _call_llm(
        self,
        system_prompt: str | None = None,
        messages: list[Content] | None = None,
        *,
        use_primary: bool = True,
        search_enabled: bool = True,
        toolset: LLMToolset | None = None,
    ) -> str:
        if use_primary and self._primary_blocked():
            use_primary = False

        model = self._model if use_primary else self._fallback_model
        # The fallback model is not tool-capable; memory is read-only there.
        active_toolset = toolset if use_primary else None
        active_search = search_enabled if use_primary else False

        self.logger.info(
            "LLM call",
            model=model,
            message_count=len(messages or []),
            primary_blocked=not use_primary,
            search_enabled=active_search,
            tool_count=len(active_toolset.declarations) if active_toolset is not None else 0,
        )

        contents = list(messages or [])
        try:
            return await self._run_tool_loop(
                model=model,
                contents=contents,
                system_prompt=system_prompt,
                search_enabled=active_search,
                toolset=active_toolset,
            )
        except Exception as e:
            if use_primary and self._is_quota_error(e):
                self._primary_blocked_until = datetime.now(UTC) + timedelta(seconds=_PRIMARY_BLOCK_SECONDS)
                self.logger.info(
                    "Primary model rate-limited, falling back",
                    error=str(e),
                    fallback=self._fallback_model,
                )
                return await self._call_llm(
                    system_prompt,
                    messages,
                    use_primary=False,
                    search_enabled=False,
                    toolset=None,
                )

            # Built-in search plus custom tools is a preview combination. If it fails,
            # keep the memory tools and give up grounding for this turn.
            if use_primary and active_search and active_toolset is not None:
                self.logger.warning("Search plus tools failed, retrying without search", error=str(e))
                return await self._call_llm(
                    system_prompt,
                    messages,
                    use_primary=True,
                    search_enabled=False,
                    toolset=toolset,
                )
            raise

    async def _run_tool_loop(
        self,
        *,
        model: str,
        contents: list[Content],
        system_prompt: str | None,
        search_enabled: bool,
        toolset: LLMToolset | None,
    ) -> str:
        config = self._build_config(system_prompt, search_enabled=search_enabled, toolset=toolset)

        for round_number in range(1, _MAX_TOOL_ROUNDS + 1):
            response = await asyncio.to_thread(
                self._client.models.generate_content,
                model=model,
                contents=contents,
                config=config,
            )
            calls = getattr(response, "function_calls", None) or []
            candidates = getattr(response, "candidates", None) or []
            grounding = getattr(candidates[0], "grounding_metadata", None) if candidates else None
            search_queries = getattr(grounding, "web_search_queries", None) or []
            self.logger.info(
                "LLM response",
                model=model,
                round=round_number,
                function_calls=len(calls),
                search_queries=len(search_queries),
            )
            if toolset is None or not calls:
                return response.text or ""

            if round_number == _MAX_TOOL_ROUNDS:
                self.logger.warning("Tool loop limit reached", model=model, rounds=round_number)
                return response.text or ""

            if candidates and candidates[0].content is not None:
                # Keep the model's tool-call parts (including Gemini's signatures) in history.
                contents.append(candidates[0].content)

            parts: list[Part] = []
            for call in calls:
                name = call.name or ""
                args = call.args or {}
                self.logger.info("LLM tool call", model=model, name=name, tool_id=call.id, round=round_number)
                try:
                    result = await toolset.execute(name, args)
                except Exception as e:
                    self.logger.exception("LLM tool failed", name=name, tool_id=call.id, error=e)
                    result = {"error": "tool_failed", "message": str(e)}
                parts.append(Part.from_function_response(name=name, response=result, id=call.id))

            contents.append(Content(role="user", parts=parts))

        return ""

    def _build_messages(self, request: LLMRequest) -> list[Content]:
        messages: list[Content] = []

        if request.context_messages:
            for message in request.context_messages:
                messages.append(
                    Content(
                        role=message.role,
                        parts=[Part(text=message.content)],
                    )
                )

        messages.append(
            Content(
                role="user",
                parts=[Part(text=request.user_prompt)],
            )
        )

        return messages
