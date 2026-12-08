"""`/user-settings` command: ephemeral panel and service wiring."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.cogs.user_settings import UserSettingsCog
from songbird.ui.views.user_settings import UserSettingsView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx, make_member

pytestmark = pytest.mark.discord


def _fake(ctx: object) -> FakeCtx:
    return cast(FakeCtx, ctx)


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


async def test_export_reports_a_failed_send(fake_bot: SongbirdBot) -> None:
    cog = UserSettingsCog(fake_bot)
    response = cast(Any, SimpleNamespace(status=413, reason="Payload Too Large"))
    error = discord.HTTPException(response=response, message="too large")
    send = AsyncMock(side_effect=[error, None])
    interaction = SimpleNamespace(
        user=make_member(id=7),
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
        followup=SimpleNamespace(send=send),
        edit_original_response=AsyncMock(),
    )
    cast(Any, cog.services).chat = SimpleNamespace(export_data=AsyncMock(return_value={"conversation": []}))

    await cog._data_action(cast(Any, interaction), 7, "export")

    assert send.await_count == 2
    assert send.await_args is not None
    assert "couldn't send your data export" in send.await_args.args[0]
