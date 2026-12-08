"""The shared `BaseCog` response path builds the expected embeds and mentions."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import discord
import pytest
from discord.ext import commands
from tests.support.discord import FakeCtx

from songbird.bot import SongbirdBot
from songbird.cogs.base import BaseCog

pytestmark = pytest.mark.discord


class DummyCog(BaseCog):
    pass


def _fake(ctx: discord.ApplicationContext) -> FakeCtx:
    # The fixtures hand out real py-cord types; the recording state lives on the fake.
    return cast(FakeCtx, ctx)


@pytest.mark.parametrize(
    ("method", "title", "colour", "ephemeral"),
    [
        ("send_error", "Error", discord.Color.red(), True),
        ("send_success", "Success", discord.Colour.green(), False),
    ],
)
async def test_send_embed_builds_the_expected_embed(
    method: str,
    title: str,
    colour: discord.Colour,
    ephemeral: bool,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)

    await getattr(DummyCog(fake_bot), method)(fake_ctx, "message")

    assert ctx.last_embed is not None
    assert ctx.last_embed.title == title
    assert ctx.last_embed.description == "message"
    assert ctx.last_embed.colour == colour
    assert ctx.last_ephemeral is ephemeral

    allowed_mentions = ctx.respond_calls[0]["allowed_mentions"]
    assert isinstance(allowed_mentions, discord.AllowedMentions)
    assert allowed_mentions.everyone is False
    assert allowed_mentions.users is False
    assert allowed_mentions.roles is False
    assert allowed_mentions.replied_user is False


async def test_http_exception_falls_back_to_followup(
    monkeypatch: pytest.MonkeyPatch,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)

    async def _raise(*_args: Any, **_kwargs: Any) -> None:
        response = cast(Any, SimpleNamespace(status=400, reason="Bad Request"))
        raise discord.HTTPException(response=response, message="already responded")

    monkeypatch.setattr(fake_ctx, "respond", _raise)

    await DummyCog(fake_bot).send_error(fake_ctx, "boom")

    assert len(ctx.followup.calls) == 1
    method, kwargs = ctx.followup.calls[0]
    assert method == "send"
    assert kwargs["embed"].title == "Error"
    assert kwargs["ephemeral"] is True


async def test_banned_user_fails_the_pre_command_hook(
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)
    check = AsyncMock(return_value=True)
    cast(Any, fake_bot.services).management = SimpleNamespace(
        is_user_banned=check,
        is_guild_banned=AsyncMock(return_value=False),
    )

    with pytest.raises(commands.CheckFailure):
        await DummyCog(fake_bot).cog_before_invoke(fake_ctx)

    check.assert_awaited_once_with(ctx.author.id)


async def test_banned_guild_fails_the_pre_command_hook(
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    guild_check = AsyncMock(return_value=True)
    cast(Any, fake_bot.services).management = SimpleNamespace(
        is_user_banned=AsyncMock(return_value=False),
        is_guild_banned=guild_check,
    )

    with pytest.raises(commands.CheckFailure):
        await DummyCog(fake_bot).cog_before_invoke(fake_ctx)

    guild_check.assert_awaited_once_with(_fake(fake_ctx).guild.id)


async def test_unbanned_user_passes_the_pre_command_hook(
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    check = AsyncMock(return_value=False)
    cast(Any, fake_bot.services).management = SimpleNamespace(
        is_user_banned=check,
        is_guild_banned=AsyncMock(return_value=False),
    )

    await DummyCog(fake_bot).cog_before_invoke(fake_ctx)

    check.assert_awaited_once_with(fake_ctx.author.id)


async def test_owner_skips_the_ban_check(
    monkeypatch: pytest.MonkeyPatch,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    check = AsyncMock(return_value=True)
    cast(Any, fake_bot.services).management = SimpleNamespace(
        is_user_banned=check,
        is_guild_banned=AsyncMock(return_value=False),
    )
    monkeypatch.setattr(fake_bot, "is_owner", AsyncMock(return_value=True))

    await DummyCog(fake_bot).cog_before_invoke(fake_ctx)

    check.assert_not_awaited()


async def test_dm_context_skips_the_guild_ban_check(
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)
    ctx.guild = cast(Any, None)
    guild_check = AsyncMock(return_value=True)
    cast(Any, fake_bot.services).management = SimpleNamespace(
        is_user_banned=AsyncMock(return_value=False),
        is_guild_banned=guild_check,
    )

    await DummyCog(fake_bot).cog_before_invoke(fake_ctx)

    guild_check.assert_not_awaited()


async def test_double_http_failure_is_swallowed(
    monkeypatch: pytest.MonkeyPatch,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)

    async def _raise(*_args: Any, **_kwargs: Any) -> None:
        response = cast(Any, SimpleNamespace(status=400, reason="Bad Request"))
        raise discord.HTTPException(response=response, message="nope")

    monkeypatch.setattr(fake_ctx, "respond", _raise)
    cast(Any, ctx.followup).send = _raise

    await DummyCog(fake_bot).send_error(fake_ctx, "boom")
