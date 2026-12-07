"""Function declarations the chat model uses to save and update memories."""

from typing import Any

from google.genai.types import FunctionDeclaration, Schema, Type

from songbird.db.models.chat.exceptions import MemoryDuplicateError, MemoryLimitError, MemoryNotFoundError
from songbird.models.conversation import MemoryAction
from songbird.services.memory import MEMORY_LIMIT, MEMORY_MAX_CHARS, MEMORY_WARN_AT, MemoryService


class MemoryToolset:
    """One chat turn's memory tools, with a single write allowed per turn."""

    def __init__(self, memory: MemoryService, user_id: int) -> None:
        self._memory = memory
        self._user_id = user_id
        self._writes: list[tuple[int, MemoryAction]] = []

    @property
    def declarations(self) -> list[FunctionDeclaration]:
        return [
            FunctionDeclaration(
                name="save_memory",
                description=(
                    "Save one durable fact about the user that will matter in future conversations. "
                    "Use it for identity, preferences, ongoing projects, and boundaries the user states. "
                    "Do not save transient details, secrets, or the current conversation. "
                    "If the fact depends on current information (weather, prices, news, schedules), "
                    "confirm it with web search in this same turn before saving, and never save a guess. "
                    "Check the memories already in the system prompt first; if the fact is there, "
                    "use update_memory instead. Only one memory write is allowed per turn."
                ),
                parameters=Schema(
                    type=Type.OBJECT,
                    properties={
                        "content": Schema(
                            type=Type.STRING,
                            description=f"One atomic fact, at most {MEMORY_MAX_CHARS} characters.",
                            max_length=MEMORY_MAX_CHARS,
                        )
                    },
                    required=["content"],
                ),
            ),
            FunctionDeclaration(
                name="update_memory",
                description=(
                    "Replace an existing memory by its id when the user corrects or refines a fact. "
                    "Use the id shown in the memories section of the system prompt. "
                    "Only one memory write is allowed per turn."
                ),
                parameters=Schema(
                    type=Type.OBJECT,
                    properties={
                        "memory_id": Schema(type=Type.INTEGER, description="The id shown in the memory list."),
                        "content": Schema(
                            type=Type.STRING,
                            description=f"The corrected fact, at most {MEMORY_MAX_CHARS} characters.",
                            max_length=MEMORY_MAX_CHARS,
                        ),
                    },
                    required=["memory_id", "content"],
                ),
            ),
        ]

    @property
    def last_write(self) -> tuple[int, MemoryAction] | None:
        return self._writes[-1] if self._writes else None

    async def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if len(self._writes) >= 1:
            return {"error": "write_limit", "message": "Only one memory write is allowed per turn."}

        if name == "save_memory":
            return await self._save(str(args.get("content", "")))
        if name == "update_memory":
            try:
                memory_id = int(args.get("memory_id", 0))
            except (TypeError, ValueError):
                return {"error": "invalid_id", "message": "memory_id must be an integer."}
            return await self._update(memory_id, str(args.get("content", "")))
        return {"error": "unknown_tool", "message": f"Unknown memory tool: {name}"}

    async def _save(self, content: str) -> dict[str, Any]:
        content = content.strip()
        if not 1 <= len(content) <= MEMORY_MAX_CHARS:
            return {"error": "invalid_content", "message": f"a memory must be 1-{MEMORY_MAX_CHARS} characters"}
        try:
            used = await self._memory.count(self._user_id)
            if used >= MEMORY_LIMIT:
                return {
                    "error": "memory_full",
                    "message": (
                        f"Memory is full ({MEMORY_LIMIT} of {MEMORY_LIMIT}). Update an existing memory "
                        "or ask the user to delete one."
                    ),
                }

            memory = await self._memory.create(self._user_id, content)
        except MemoryLimitError:
            return {"error": "memory_full", "message": f"Memory is full ({MEMORY_LIMIT} of {MEMORY_LIMIT})."}
        except MemoryDuplicateError:
            return {"error": "duplicate", "message": "That fact is already stored; update it instead."}
        except ValueError as e:
            return {"error": "invalid_content", "message": str(e)}

        self._writes.append((memory.id, MemoryAction.SAVED))
        result: dict[str, Any] = {"status": "saved", "id": memory.id, "used": used + 1, "limit": MEMORY_LIMIT}
        if used + 1 == MEMORY_WARN_AT:
            result["warning"] = f"You now have {MEMORY_WARN_AT} of {MEMORY_LIMIT} memories. Mention the limit to the user once."
        return result

    async def _update(self, memory_id: int, content: str) -> dict[str, Any]:
        content = content.strip()
        if not 1 <= len(content) <= MEMORY_MAX_CHARS:
            return {"error": "invalid_content", "message": f"a memory must be 1-{MEMORY_MAX_CHARS} characters"}
        try:
            memory = await self._memory.update(memory_id, self._user_id, content)
        except MemoryNotFoundError:
            return {"error": "not_found", "message": "No memory with that id belongs to this user."}
        except MemoryDuplicateError:
            return {"error": "duplicate", "message": "Another memory already says that."}
        except ValueError as e:
            return {"error": "invalid_content", "message": str(e)}

        self._writes.append((memory.id, MemoryAction.UPDATED))
        return {"status": "updated", "id": memory.id}
