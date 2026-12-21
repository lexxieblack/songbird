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
    UrlContext,
)
from structlog import BoundLogger

from songbird.models.llm import LLMRequest, LLMResult, LLMSource
from songbird.utils.logging import get_logger
from songbird.utils.urls import extract_urls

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


class CombinedToolset:
    """Route one chat turn's tool calls across several toolsets."""

    def __init__(self, *toolsets: LLMToolset) -> None:
        self._by_name: dict[str, LLMToolset] = {}
        declarations: list[FunctionDeclaration] = []
        for toolset in toolsets:
            for declaration in toolset.declarations:
                name = declaration.name
                if name is None:
                    raise ValueError("a tool declaration requires a name")
                if name in self._by_name:
                    raise ValueError(f"duplicate tool declaration: {name}")
                self._by_name[name] = toolset
                declarations.append(declaration)
        self._declarations = declarations

    @property
    def declarations(self) -> list[FunctionDeclaration]:
        return self._declarations

    async def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        toolset = self._by_name.get(name)
        if toolset is None:
            return {"error": "unknown_tool", "message": f"Unknown tool: {name}"}
        return await toolset.execute(name, args)


def _is_url_success(status: object) -> bool:
    return status is not None and str(status).upper().endswith("SUCCESS")


def _sources_from(candidates: list[Any]) -> tuple[list[LLMSource], list[str], bool]:
    """Pull search citations and url_context retrievals out of one response."""
    if not candidates:
        return [], [], False

    candidate = candidates[0]
    sources: list[LLMSource] = []
    failed: list[str] = []
    read = False
    seen: set[str] = set()

    grounding = getattr(candidate, "grounding_metadata", None)
    for chunk in getattr(grounding, "grounding_chunks", None) or []:
        web = getattr(chunk, "web", None)
        url = getattr(web, "uri", None)
        if isinstance(url, str) and url and url not in seen:
            seen.add(url)
            title = getattr(web, "title", None)
            sources.append(LLMSource(url=url, title=title if isinstance(title, str) else None))

    metadata = getattr(candidate, "url_context_metadata", None)
    for item in getattr(metadata, "url_metadata", None) or []:
        url = getattr(item, "retrieved_url", None)
        if not isinstance(url, str) or not url:
            continue
        status = getattr(item, "url_retrieval_status", None)
        if _is_url_success(status):
            read = True
            if url not in seen:
                seen.add(url)
                sources.append(LLMSource(url=url))
        elif url not in failed:
            failed.append(url)

    return sources, failed, read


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
                api_version="v1beta",  # system_instruction, google_search, and url_context are not available on v1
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

    async def call(self, request: LLMRequest, *, toolset: LLMToolset | None = None) -> LLMResult:
        messages = self._build_messages(request)
        requested_urls = extract_urls(request.user_prompt)
        result = await self._call_llm(
            request.system_prompt,
            messages,
            search_enabled=request.search_enabled,
            url_context_enabled=bool(requested_urls),
            toolset=toolset,
        )
        result.urls_requested = bool(requested_urls)
        return result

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
        url_context_enabled: bool = False,
        toolset: LLMToolset | None = None,
    ) -> GenerateContentConfig:
        tools: list[Any] = []
        if search_enabled:
            tools.append(Tool(google_search=GoogleSearch()))
        if url_context_enabled:
            tools.append(Tool(url_context=UrlContext()))
        if toolset is not None:
            tools.append(Tool(function_declarations=toolset.declarations))

        # Server-side tools and custom functions only combine when this flag is on; without it
        # Gemini rejects the request with INVALID_ARGUMENT.
        has_server_tools = search_enabled or url_context_enabled
        tool_config = ToolConfig(include_server_side_tool_invocations=True) if has_server_tools and toolset is not None else None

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
        url_context_enabled: bool = False,
        toolset: LLMToolset | None = None,
    ) -> LLMResult:
        if use_primary and self._primary_blocked():
            use_primary = False

        model = self._model if use_primary else self._fallback_model
        # The fallback model is not tool-capable and cannot view images.
        active_toolset = toolset if use_primary else None
        active_search = search_enabled if use_primary else False
        active_url_context = url_context_enabled if use_primary else False
        if not use_primary:
            messages = self._strip_images(messages)

        self.logger.info(
            "LLM call",
            model=model,
            message_count=len(messages or []),
            image_count=self._image_count(messages),
            primary_blocked=not use_primary,
            search_enabled=active_search,
            url_context_enabled=active_url_context,
            tool_count=len(active_toolset.declarations) if active_toolset is not None else 0,
        )

        contents = list(messages or [])
        try:
            return await self._run_tool_loop(
                model=model,
                contents=contents,
                system_prompt=system_prompt,
                search_enabled=active_search,
                url_context_enabled=active_url_context,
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
                    self._strip_images(messages),
                    use_primary=False,
                    search_enabled=False,
                    url_context_enabled=False,
                    toolset=None,
                )

            # Built-in tools plus custom tools is a preview combination. If it fails,
            # keep the memory tools and give up grounding for this turn.
            if use_primary and (active_search or active_url_context) and active_toolset is not None:
                self.logger.warning("Server tools plus functions failed, retrying without them", error=str(e))
                return await self._call_llm(
                    system_prompt,
                    messages,
                    use_primary=True,
                    search_enabled=False,
                    url_context_enabled=False,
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
        url_context_enabled: bool,
        toolset: LLMToolset | None,
    ) -> LLMResult:
        config = self._build_config(
            system_prompt,
            search_enabled=search_enabled,
            url_context_enabled=url_context_enabled,
            toolset=toolset,
        )
        sources: list[LLMSource] = []
        failed_urls: list[str] = []
        seen: set[str] = set()
        urls_read = False

        # One extra round lets the calls from the last tool round run before the final answer.
        for round_number in range(1, _MAX_TOOL_ROUNDS + 2):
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

            round_sources, round_failed, round_read = _sources_from(candidates)
            for source in round_sources:
                if source.url not in seen:
                    seen.add(source.url)
                    sources.append(source)
            for url in round_failed:
                if url not in failed_urls:
                    failed_urls.append(url)
            urls_read = urls_read or round_read

            self.logger.info(
                "LLM response",
                model=model,
                round=round_number,
                function_calls=len(calls),
                search_queries=len(search_queries),
                sources=len(sources),
                failed_urls=len(failed_urls),
            )

            if toolset is None or not calls:
                return LLMResult(
                    text=response.text or "",
                    sources=sources,
                    failed_urls=failed_urls,
                    url_context_attempted=url_context_enabled,
                    urls_read=urls_read,
                )

            if round_number > _MAX_TOOL_ROUNDS:
                self.logger.warning("Tool loop limit reached", model=model, rounds=_MAX_TOOL_ROUNDS)
                return LLMResult(
                    text=response.text or "",
                    sources=sources,
                    failed_urls=failed_urls,
                    url_context_attempted=url_context_enabled,
                    urls_read=urls_read,
                )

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

        return LLMResult(
            text="",
            sources=sources,
            failed_urls=failed_urls,
            url_context_attempted=url_context_enabled,
            urls_read=urls_read,
        )

    @staticmethod
    def _image_count(messages: list[Content] | None) -> int:
        return sum(1 for content in messages or [] for part in content.parts or [] if part.inline_data is not None)

    @staticmethod
    def _strip_images(messages: list[Content] | None) -> list[Content]:
        """Drop inline images for the text-only fallback, leaving the model a note."""
        if not messages:
            return []
        result: list[Content] = []
        for content in messages:
            parts: list[Part] = []
            dropped = False
            for part in content.parts or []:
                if part.inline_data is not None:
                    dropped = True
                    continue
                parts.append(part)
            if dropped:
                parts.append(Part(text="[image unavailable: the fallback model cannot view images]"))
            if parts:
                result.append(Content(role=content.role, parts=parts))
        return result

    def _build_messages(self, request: LLMRequest) -> list[Content]:
        turns: list[tuple[str, list[Part]]] = []

        for message in request.context_messages or []:
            # Gemini rejects history that starts on a model turn or repeats a role.
            if not turns and message.role != "user":
                continue
            if turns and turns[-1][0] == message.role:
                turns[-1][1].append(Part(text=message.content))
                continue
            turns.append((message.role, [Part(text=message.content)]))

        if turns and turns[-1][0] == "user":
            turns[-1][1].append(Part(text=request.user_prompt))
        else:
            turns.append(("user", [Part(text=request.user_prompt)]))

        turns[-1][1].extend(Part.from_bytes(data=image.data, mime_type=image.mime_type) for image in request.images)

        return [Content(role=role, parts=parts) for role, parts in turns]
