"""Daily posting: send, mark the date, and skip missing guilds or channels."""

import asyncio
from datetime import date
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.config import Settings
from songbird.listeners.games import post_daily
from songbird.ui.games.transmission import DailyPlayView
from tests.support.discord import make_channel, make_fake_bot, make_guild

pytestmark = pytest.mark.discord

TODAY = date(2026, 12, 9)


def _bot(settings: Settings) -> tuple[SongbirdBot, Any, Any]:
    bot = make_fake_bot(settings)
    guild = make_guild()
    channel = make_channel()
    cast(Any, channel).send = AsyncMock()
    cast(Any, guild).get_channel_or_thread.return_value = channel
    cast(Any, bot).get_guild = MagicMock(return_value=guild)
    cast(Any, bot).services.daily = SimpleNamespace(
        post_targets=AsyncMock(return_value=[SimpleNamespace(guild_id=1, daily_channel_id=100)]),
        mark_posted=AsyncMock(),
    )
    return bot, guild, channel


async def test_post_daily_sends_and_marks_the_date(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot, _, channel = _bot(settings)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())

    await post_daily(bot, TODAY)

    channel.send.assert_awaited_once()
    sent = channel.send.await_args.kwargs
    assert isinstance(sent["view"], DailyPlayView)
    assert TODAY.isoformat() in sent["embed"].description
    cast(Any, bot).services.daily.mark_posted.assert_awaited_once_with(1, TODAY)


async def test_a_missing_guild_is_skipped(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot, _, channel = _bot(settings)
    cast(Any, bot).get_guild = MagicMock(return_value=None)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())

    await post_daily(bot, TODAY)

    channel.send.assert_not_awaited()
    cast(Any, bot).services.daily.mark_posted.assert_not_awaited()


async def test_a_missing_channel_is_skipped(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot, guild, channel = _bot(settings)
    guild.get_channel_or_thread.return_value = None
    response = SimpleNamespace(status=404, reason="Not Found")
    cast(Any, bot).fetch_channel = AsyncMock(side_effect=discord.NotFound(cast(Any, response), "gone"))
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())

    await post_daily(bot, TODAY)

    channel.send.assert_not_awaited()
    cast(Any, bot).services.daily.mark_posted.assert_not_awaited()
