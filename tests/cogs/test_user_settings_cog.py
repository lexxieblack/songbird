"""`/user-settings` command: ephemeral panel and service wiring."""

from typing import cast

import pytest

from songbird.bot import SongbirdBot
from songbird.cogs.user_settings import UserSettingsCog
from songbird.ui.views.user_settings import UserSettingsView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx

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
