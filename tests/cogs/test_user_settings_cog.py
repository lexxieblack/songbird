"""`/user-settings` commands: panel wiring, data actions and memory management."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.cogs.user_settings import UserSettingsCog
from songbird.db.models.chat.user_memory import MemorySource, UserMemory
from songbird.ui.views.user_settings import UserSettingsView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx
from tests.ui.fakes import FakeInteraction, as_interaction, button_in, confirm_button, header_subtitle

pytestmark = pytest.mark.discord


def _fake(ctx: object) -> FakeCtx:
    return cast(FakeCtx, ctx)


def _memory(content: str = "likes tea") -> UserMemory:
    return UserMemory(
        id=1,
        user_id=7,
        content=content,
        source=MemorySource.USER,
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 1, tzinfo=UTC),
    )


@pytest.fixture
def cog(fake_bot: SongbirdBot) -> UserSettingsCog:
    return UserSettingsCog(fake_bot)


async def _open_panel(cog: UserSettingsCog, fake_ctx: object) -> Any:
    cast(Any, fake_ctx).author.id = 7
    await invoke(cog, "user_settings", cast(Any, fake_ctx))
    return cast(FakeCtx, fake_ctx).followup.calls[0][1]["view"]


async def _open_category(view: object, category: str) -> Any:
    select = cast(Any, view).children[1].children[0]
    select._selected_values = [category]
    select._interaction = SimpleNamespace(data={"values": [category]})
    interaction = FakeInteraction()
    await select.callback(as_interaction(interaction))
    return interaction.edit_original[-1]["view"]


async def _open_memory_list(cog: UserSettingsCog, fake_ctx: object) -> Any:
    ai_view = await _open_category(await _open_panel(cog, fake_ctx), "ai")
    interaction = FakeInteraction()
    await button_in(ai_view, "Manage memories").callback(as_interaction(interaction))
    return interaction.edit_original[-1]["view"]


async def test_user_settings_opens_an_ephemeral_panel(
    fake_bot: SongbirdBot,
    fake_ctx: object,
) -> None:
    cog = UserSettingsCog(fake_bot)
    ctx = _fake(fake_ctx)

    await invoke(cog, "user_settings", fake_ctx)  # type: ignore[arg-type]

    assert ctx.defer_calls == [{"ephemeral": True}]
    method, kwargs = ctx.followup.calls[0]
    assert method == "send"
    assert isinstance(kwargs["view"], UserSettingsView)
    assert kwargs["ephemeral"] is True


async def test_export_sends_a_json_file_and_rerenders_the_panel(
    cog: UserSettingsCog,
    fake_ctx: object,
) -> None:
    chat = SimpleNamespace(export_data=AsyncMock(return_value={"conversation": [1]}))
    cast(Any, cog.services).chat = chat
    data_view = await _open_category(await _open_panel(cog, fake_ctx), "data")
    interaction = FakeInteraction()

    await button_in(data_view, "Export").callback(as_interaction(interaction))

    chat.export_data.assert_awaited_once_with(user_id=7)
    file = interaction.followup.messages[0]["file"]
    assert json.loads(file.fp.getvalue()) == {"conversation": [1]}
    assert interaction.edit_original[-1]["view"] is not None


async def test_export_reports_a_failed_send(
    cog: UserSettingsCog,
    fake_ctx: object,
) -> None:
    response = cast(Any, SimpleNamespace(status=413, reason="Payload Too Large"))
    error = discord.HTTPException(response=response, message="too large")
    send = AsyncMock(side_effect=[error, None])
    cast(Any, cog.services).chat = SimpleNamespace(export_data=AsyncMock(return_value={"conversation": []}))
    data_view = await _open_category(await _open_panel(cog, fake_ctx), "data")
    interaction = FakeInteraction()
    setattr(interaction.followup, "send", send)  # noqa: B010 - shadow the recording fake

    await button_in(data_view, "Export").callback(as_interaction(interaction))

    assert send.await_count == 2
    assert send.await_args is not None
    assert "couldn't send your data export" in send.await_args.args[0]


async def test_export_is_rate_limited(
    cog: UserSettingsCog,
    fake_ctx: object,
) -> None:
    cast(Any, cog.services).chat = SimpleNamespace(export_data=AsyncMock(return_value={"conversation": []}))
    data_view = await _open_category(await _open_panel(cog, fake_ctx), "data")
    button = button_in(data_view, "Export")

    await button.callback(as_interaction(FakeInteraction()))
    second = FakeInteraction()
    await button.callback(as_interaction(second))

    assert "Export is on cooldown" in second.response.messages[-1]["args"][0]


@pytest.mark.parametrize(
    ("label", "method", "return_value", "message"),
    [
        ("Reset", "clear", 3, "Deleted 3 messages."),
        ("Delete", "delete_last", True, "The last message was removed."),
        ("Delete", "delete_last", False, "There was no message to remove."),
    ],
)
async def test_data_actions_run_their_own_service_method(
    cog: UserSettingsCog,
    fake_ctx: object,
    label: str,
    method: str,
    return_value: object,
    message: str,
) -> None:
    chat = SimpleNamespace(
        clear=AsyncMock(return_value=3),
        delete_last=AsyncMock(return_value=True),
    )
    setattr(chat, method, AsyncMock(return_value=return_value))
    cast(Any, cog.services).chat = chat
    data_view = await _open_category(await _open_panel(cog, fake_ctx), "data")
    interaction = FakeInteraction()

    await button_in(data_view, label).callback(as_interaction(interaction))
    confirm = interaction.response.edits[0]["view"]
    confirmed = FakeInteraction()
    await confirm_button(confirm).callback(as_interaction(confirmed))

    getattr(chat, method).assert_awaited_once_with(user_id=7)
    assert header_subtitle(confirmed.edit_original[-1]["view"]) == message


async def test_erase_deletes_data_and_invalidates_the_settings_cache(
    cog: UserSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: object,
) -> None:
    management = cast(Any, fake_bot.services).management
    management.erase_user = AsyncMock()
    invalidate = MagicMock()
    cast(Any, fake_bot.services).user_settings.invalidate = invalidate
    data_view = await _open_category(await _open_panel(cog, fake_ctx), "data")
    interaction = FakeInteraction()

    await button_in(data_view, "Erase").callback(as_interaction(interaction))
    confirm = interaction.response.edits[0]["view"]
    confirmed = FakeInteraction()
    await confirm_button(confirm).callback(as_interaction(confirmed))

    management.erase_user.assert_awaited_once_with(7)
    invalidate.assert_called_once_with(7)
    assert header_subtitle(confirmed.edit_original[-1]["view"]) == "Your stored data was erased."


async def test_manage_memories_opens_the_memory_list(
    cog: UserSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: object,
) -> None:
    cast(Any, fake_bot.services).memory.list = AsyncMock(return_value=[_memory()])

    view = await _open_memory_list(cog, fake_ctx)

    cast(Any, fake_bot.services).memory.list.assert_awaited_once_with(7)
    assert view is not None


async def test_add_memory_saves_it_as_a_user_memory(
    cog: UserSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: object,
) -> None:
    memory_service = cast(Any, fake_bot.services).memory
    list_view = await _open_memory_list(cog, fake_ctx)
    add_interaction = FakeInteraction()

    await button_in(list_view, "Add memory").callback(as_interaction(add_interaction))
    modal = cast(Any, add_interaction.response.modals[0])
    modal.input.value = "likes tea"
    submit = FakeInteraction()

    await modal.callback(as_interaction(submit))

    memory_service.create.assert_awaited_once_with(7, "likes tea", source=MemorySource.USER)
    assert submit.response.messages[0]["args"] == ("Memory saved.",)


async def test_edit_memory_saves_the_new_text(
    cog: UserSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: object,
) -> None:
    memory_service = cast(Any, fake_bot.services).memory
    memory_service.list = AsyncMock(return_value=[_memory("old text")])
    memory_service.find = AsyncMock(return_value=_memory("old text"))
    list_view = await _open_memory_list(cog, fake_ctx)
    edit_interaction = FakeInteraction()

    await button_in(list_view, "Edit").callback(as_interaction(edit_interaction))
    modal = cast(Any, edit_interaction.response.modals[0])
    assert modal.input.value == "old text"
    modal.input.value = "new text"
    submit = FakeInteraction()

    await modal.callback(as_interaction(submit))

    memory_service.update.assert_awaited_once_with(1, 7, "new text")
    assert submit.response.messages[0]["args"] == ("Memory updated.",)


async def test_forget_all_deletes_every_memory(
    cog: UserSettingsCog,
    fake_bot: SongbirdBot,
    fake_ctx: object,
) -> None:
    memory_service = cast(Any, fake_bot.services).memory
    memory_service.delete_all = AsyncMock(return_value=3)
    list_view = await _open_memory_list(cog, fake_ctx)
    interaction = FakeInteraction()

    await button_in(list_view, "Forget all").callback(as_interaction(interaction))
    confirm = interaction.response.edits[0]["view"]
    confirmed = FakeInteraction()
    await confirm_button(confirm).callback(as_interaction(confirmed))

    memory_service.delete_all.assert_awaited_once_with(7)
    assert header_subtitle(confirmed.edit_original[-1]["view"]) == "Deleted 3 memories."
