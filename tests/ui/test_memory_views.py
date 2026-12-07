"""Memory button and editor views: owner check and ephemeral editor."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

from songbird.db.models.chat.user_memory import MemorySource, UserMemory
from songbird.ui.views.memory import MemoryButtonView, MemoryEditorView
from tests.ui.fakes import FakeInteraction, as_interaction

pytestmark = pytest.mark.discord


def _memory() -> UserMemory:
    now = datetime.now(UTC)
    return UserMemory(
        id=12,
        user_id=7,
        content="likes tea",
        source=MemorySource.MODEL,
        created_at=now,
        updated_at=now,
    )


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
