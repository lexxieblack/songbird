"""Memory list, editor, and modal: pagination, owner checks, and the forget flow."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from discord.ui import ActionRow, Section

from songbird.db.models.chat.user_memory import MemorySource, UserMemory
from songbird.services.memory import MEMORY_LIMIT, MemoryService
from songbird.ui.modals.memory import MemoryEditModal
from songbird.ui.views.memory import MemoryButtonView, MemoryEditorView, MemoryListView
from tests.ui.fakes import FakeInteraction, as_interaction, container_of

pytestmark = pytest.mark.discord


def _memory_service(**methods: Any) -> MemoryService:
    return cast(MemoryService, SimpleNamespace(**methods))


def _memory(memory_id: int = 12, content: str = "likes tea") -> UserMemory:
    now = datetime.now(UTC)
    return UserMemory(
        id=memory_id,
        user_id=7,
        content=content,
        source=MemorySource.MODEL,
        created_at=now,
        updated_at=now,
    )


def _rows(view: Any) -> list[Any]:
    """The memory rows, told apart from the header by their Edit button."""
    return [
        item for item in container_of(view).items if isinstance(item, Section) and getattr(item.accessory, "label", None) == "Edit"
    ]


def _pager(view: Any) -> Any:
    return next(
        item
        for item in container_of(view).items
        if isinstance(item, ActionRow) and getattr(item.children[0], "label", None) == "Previous"
    )


def _list_view(
    memories: list[UserMemory],
    page: int = 1,
    *,
    on_page: Callable[[Any, int], Awaitable[None]] | None = None,
    on_edit: Callable[[Any, int], Awaitable[None]] | None = None,
) -> MemoryListView:
    async def ignore(*_args: Any) -> None:
        return None

    return MemoryListView(
        memories,
        page,
        on_page=on_page or ignore,
        on_edit=on_edit or ignore,
        on_add=ignore,
        on_forget_all=ignore,
        on_back=ignore,
    )


def _editor_button(view: MemoryEditorView, label: str) -> Any:
    row = next(
        item
        for item in container_of(view).items
        if isinstance(item, ActionRow) and getattr(item.children[0], "label", None) == "Edit"
    )
    return next(button for button in row.children if getattr(button, "label", None) == label)


def _confirm_buttons(view: Any) -> list[Any]:
    row = next(item for item in container_of(view).items if isinstance(item, ActionRow))
    return list(row.children)


async def test_memory_button_opens_the_ephemeral_editor() -> None:
    service = SimpleNamespace(find=AsyncMock(return_value=_memory()))
    view = MemoryButtonView(12, 7, service)  # type: ignore[arg-type]
    button = cast(Any, view.children[0])

    interaction = FakeInteraction(user_id=7)
    await button.callback(as_interaction(interaction))

    assert len(interaction.response.messages) == 1
    assert interaction.response.messages[0]["ephemeral"] is True
    assert isinstance(interaction.response.messages[0]["view"], MemoryEditorView)


async def test_memory_button_is_owner_only() -> None:
    service = SimpleNamespace(find=AsyncMock(return_value=_memory()))
    view = MemoryButtonView(12, 7, service)  # type: ignore[arg-type]
    button = cast(Any, view.children[0])

    interaction = FakeInteraction(user_id=8, permitted=False)
    await button.callback(as_interaction(interaction))

    assert interaction.response.messages[0]["ephemeral"] is True
    assert "view" not in interaction.response.messages[0]
    service.find.assert_not_awaited()


async def test_memory_button_reports_a_deleted_memory() -> None:
    service = SimpleNamespace(find=AsyncMock(return_value=None))
    view = MemoryButtonView(12, 7, service)  # type: ignore[arg-type]
    button = cast(Any, view.children[0])

    interaction = FakeInteraction(user_id=7)
    await button.callback(as_interaction(interaction))

    assert interaction.response.messages == [{"args": ("That memory no longer exists.",), "ephemeral": True}]


async def test_memory_list_view_paginates_and_clamps() -> None:
    memories = [_memory(memory_id=index, content=f"fact {index}") for index in range(1, 13)]
    pages: list[int] = []

    async def on_page(_interaction: Any, page: int) -> None:
        pages.append(page)

    view = _list_view(memories, page=99, on_page=on_page)

    assert container_of(view).items[0].items[1].content == f"-# 12 of {MEMORY_LIMIT} · Page 3 of 3"
    assert [row.items[0].content.split("\n")[0] for row in _rows(view)] == ["**fact 11**", "**fact 12**"]

    await _pager(view).children[0].callback(as_interaction(FakeInteraction()))
    await _pager(view).children[1].callback(as_interaction(FakeInteraction()))

    assert pages == [2, 4]


async def test_memory_list_view_single_page_has_no_pager() -> None:
    view = _list_view([_memory()])

    assert len(_rows(view)) == 1
    assert not any(
        isinstance(item, ActionRow) and getattr(item.children[0], "label", None) == "Previous" for item in container_of(view).items
    )


async def test_memory_list_view_empty_state() -> None:
    view = _list_view([])

    contents = [getattr(item, "content", "") for item in container_of(view).items]
    assert any("No memories yet" in content for content in contents)
    assert _rows(view) == []


async def test_memory_list_view_edit_targets_its_own_memory() -> None:
    memories = [_memory(memory_id=1, content="first"), _memory(memory_id=2, content="second")]
    edited: list[int] = []

    async def on_edit(_interaction: Any, memory_id: int) -> None:
        edited.append(memory_id)

    view = _list_view(memories, on_edit=on_edit)

    await _rows(view)[0].accessory.callback(as_interaction(FakeInteraction()))

    assert edited == [1]


async def test_memory_editor_edit_opens_a_prefilled_modal() -> None:
    service = _memory_service(update=AsyncMock(), delete=AsyncMock())
    interaction = FakeInteraction()

    await _editor_button(MemoryEditorView(_memory(content="likes tea"), service), "Edit").callback(as_interaction(interaction))

    modal = cast(MemoryEditModal, interaction.response.modals[0])
    assert modal.input.value == "likes tea"


async def test_memory_editor_edit_submits_the_new_text() -> None:
    update = AsyncMock()
    service = _memory_service(update=update, delete=AsyncMock())
    interaction = FakeInteraction()

    await _editor_button(MemoryEditorView(_memory(content="old"), service), "Edit").callback(as_interaction(interaction))
    modal = cast(MemoryEditModal, interaction.response.modals[0])
    modal.input.value = "  new  "
    submit_interaction = FakeInteraction()

    await modal.callback(as_interaction(submit_interaction))

    update.assert_awaited_once_with(12, 7, "new")
    assert submit_interaction.response.messages == [{"args": ("Memory updated.",), "ephemeral": True}]


async def test_memory_editor_edit_reports_a_failed_update() -> None:
    service = _memory_service(update=AsyncMock(side_effect=RuntimeError("boom")), delete=AsyncMock())
    interaction = FakeInteraction()

    await _editor_button(MemoryEditorView(_memory(content="old"), service), "Edit").callback(as_interaction(interaction))
    modal = cast(MemoryEditModal, interaction.response.modals[0])
    modal.input.value = "new"
    submit_interaction = FakeInteraction()

    await modal.callback(as_interaction(submit_interaction))

    assert submit_interaction.response.messages == [{"args": ("Failed to update that memory.",), "ephemeral": True}]


async def test_memory_editor_forget_cancel_restores_the_editor() -> None:
    service = _memory_service(update=AsyncMock(), delete=AsyncMock())
    view = MemoryEditorView(_memory(), service)
    interaction = FakeInteraction()

    await _editor_button(view, "Forget").callback(as_interaction(interaction))

    cancel_interaction = FakeInteraction()
    await _confirm_buttons(interaction.response.edits[0]["view"])[1].callback(as_interaction(cancel_interaction))

    assert cancel_interaction.response.edits == [{"view": view}]


async def test_memory_editor_forget_confirms_with_a_success_view() -> None:
    delete = AsyncMock(return_value=True)
    service = _memory_service(update=AsyncMock(), delete=delete)
    interaction = FakeInteraction()

    await _editor_button(MemoryEditorView(_memory(), service), "Forget").callback(as_interaction(interaction))

    confirm_interaction = FakeInteraction()
    await _confirm_buttons(interaction.response.edits[0]["view"])[0].callback(as_interaction(confirm_interaction))

    delete.assert_awaited_once_with(12, 7)
    assert confirm_interaction.response.defer_calls == [{}]
    success = confirm_interaction.edit_original[0]["view"]
    assert container_of(success).items[0].items[0].content == "## Memory forgotten"


async def test_memory_editor_forget_reports_a_missing_memory() -> None:
    service = _memory_service(update=AsyncMock(), delete=AsyncMock(return_value=False))
    interaction = FakeInteraction()

    await _editor_button(MemoryEditorView(_memory(), service), "Forget").callback(as_interaction(interaction))

    confirm_interaction = FakeInteraction()
    await _confirm_buttons(interaction.response.edits[0]["view"])[0].callback(as_interaction(confirm_interaction))

    assert confirm_interaction.followup.messages == [{"args": ("That memory no longer exists.",), "ephemeral": True}]
    assert confirm_interaction.edit_original == []


async def test_memory_editor_forget_reports_a_failed_delete() -> None:
    service = _memory_service(update=AsyncMock(), delete=AsyncMock(side_effect=RuntimeError("boom")))
    interaction = FakeInteraction()

    await _editor_button(MemoryEditorView(_memory(), service), "Forget").callback(as_interaction(interaction))

    confirm_interaction = FakeInteraction()
    await _confirm_buttons(interaction.response.edits[0]["view"])[0].callback(as_interaction(confirm_interaction))

    assert confirm_interaction.followup.messages == [{"args": ("Failed to forget that memory.",), "ephemeral": True}]
    assert confirm_interaction.edit_original == []


async def test_memory_edit_modal_submits_trimmed_text() -> None:
    submitted: list[str] = []

    async def on_submit(_interaction: Any, content: str) -> None:
        submitted.append(content)

    modal = MemoryEditModal("old", on_submit)
    modal.input.value = "  likes tea  "

    await modal.callback(as_interaction(FakeInteraction()))

    assert submitted == ["likes tea"]


async def test_memory_edit_modal_rejects_blank_text() -> None:
    submitted: list[str] = []

    async def on_submit(_interaction: Any, content: str) -> None:
        submitted.append(content)

    modal = MemoryEditModal("old", on_submit)
    modal.input.value = "   "
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert submitted == []
    assert interaction.response.messages == [{"args": ("A memory cannot be empty.",), "ephemeral": True}]
