"""Memory tool: the model's save/update surface and its write limit."""

from types import SimpleNamespace
from typing import Any

import pytest

from songbird.db.models.chat.exceptions import MemoryDuplicateError, MemoryLimitError, MemoryNotFoundError
from songbird.models.conversation import MemoryAction
from songbird.services.memory_tools import MemoryToolset


class FakeMemory:
    def __init__(self, count: int = 0) -> None:
        self.items: list[Any] = [SimpleNamespace(id=index, content=f"fact {index}") for index in range(1, count + 1)]
        self.next_id = len(self.items) + 1

    async def count(self, _user_id: int) -> int:
        return len(self.items)

    async def create(self, _user_id: int, content: str) -> Any:
        if any(item.content == content for item in self.items):
            raise MemoryDuplicateError()
        if len(self.items) >= 25:
            raise MemoryLimitError()
        item = SimpleNamespace(id=self.next_id, content=content)
        self.items.append(item)
        self.next_id += 1
        return item

    async def update(self, memory_id: int, _user_id: int, content: str) -> Any:
        for item in self.items:
            if item.id == memory_id:
                if any(other.id != memory_id and other.content.lower() == content.lower() for other in self.items):
                    raise MemoryDuplicateError()
                item.content = content
                return item
        raise MemoryNotFoundError()


async def test_save_memory_records_one_write() -> None:
    memory = FakeMemory()
    toolset = MemoryToolset(memory, 1)  # type: ignore[arg-type]

    result = await toolset.execute("save_memory", {"content": "likes tea"})

    assert result["status"] == "saved"
    assert result["used"] == 1
    assert toolset.last_write == (1, MemoryAction.SAVED)
    assert (await toolset.execute("save_memory", {"content": "likes coffee"}))["error"] == "write_limit"


async def test_save_memory_warns_at_the_threshold() -> None:
    memory = FakeMemory(count=19)
    toolset = MemoryToolset(memory, 1)  # type: ignore[arg-type]

    result = await toolset.execute("save_memory", {"content": "the twentieth fact"})

    assert result["used"] == 20
    assert "warning" in result


async def test_save_memory_blocks_at_the_cap() -> None:
    memory = FakeMemory(count=25)
    toolset = MemoryToolset(memory, 1)  # type: ignore[arg-type]

    result = await toolset.execute("save_memory", {"content": "one too many"})

    assert result["error"] == "memory_full"


async def test_duplicate_and_missing_update_are_reported() -> None:
    memory = FakeMemory()
    await MemoryToolset(memory, 1).execute("save_memory", {"content": "likes tea"})  # type: ignore[arg-type]
    await MemoryToolset(memory, 1).execute("save_memory", {"content": "likes coffee"})  # type: ignore[arg-type]

    update = MemoryToolset(memory, 1)  # type: ignore[arg-type]
    assert (await update.execute("update_memory", {"memory_id": 99, "content": "x"}))["error"] == "not_found"
    assert (await update.execute("update_memory", {"memory_id": 2, "content": "LIKES TEA"}))["error"] == "duplicate"
    assert (await update.execute("update_memory", {"memory_id": 1, "content": "likes matcha"}))["status"] == "updated"
    assert update.last_write == (1, MemoryAction.UPDATED)


async def test_update_memory_with_a_non_integer_id_is_reported() -> None:
    toolset = MemoryToolset(FakeMemory(), 1)  # type: ignore[arg-type]

    result = await toolset.execute("update_memory", {"memory_id": "abc", "content": "x"})

    assert result["error"] == "invalid_id"


async def test_invalid_content_is_reported() -> None:
    toolset = MemoryToolset(FakeMemory(), 1)  # type: ignore[arg-type]

    result = await toolset.execute("save_memory", {"content": "   "})

    assert result["error"] == "invalid_content"


async def test_null_content_is_not_saved_as_the_word_none() -> None:
    memory = FakeMemory()
    toolset = MemoryToolset(memory, 1)  # type: ignore[arg-type]

    result = await toolset.execute("save_memory", {"content": None})

    assert result["error"] == "invalid_content"
    assert memory.items == []


async def test_null_update_content_is_rejected() -> None:
    memory = FakeMemory()
    toolset = MemoryToolset(memory, 1)  # type: ignore[arg-type]
    await toolset.execute("save_memory", {"content": "likes tea"})

    update = MemoryToolset(memory, 1)  # type: ignore[arg-type]
    result = await update.execute("update_memory", {"memory_id": 1, "content": None})

    assert result["error"] == "invalid_content"
    assert memory.items[0].content == "likes tea"


@pytest.mark.parametrize("name", ["unknown", "delete_memory"])
async def test_unknown_tool_is_reported(name: str) -> None:
    toolset = MemoryToolset(FakeMemory(), 1)  # type: ignore[arg-type]

    assert (await toolset.execute(name, {}))["error"] == "unknown_tool"
