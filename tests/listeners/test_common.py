"""`send_messages` splits replies and never pings anyone."""

from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from songbird.listeners.common import send_messages
from tests.support.discord import make_channel

pytestmark = pytest.mark.discord


async def test_sends_short_text_without_mentions() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)

    await send_messages(channel, "hello")

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.args == ("hello",)
    allowed_mentions = send.await_args.kwargs["allowed_mentions"]
    assert isinstance(allowed_mentions, discord.AllowedMentions)
    assert allowed_mentions.everyone is False
    assert allowed_mentions.users is False


async def test_splits_long_text_into_multiple_messages() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)
    text = "a" * 1500 + "\n\n" + "b" * 1500

    await send_messages(channel, text)

    assert send.await_count == 2
    assert [call.args[0] for call in send.await_args_list] == ["a" * 1500, "b" * 1500]


async def test_long_codeblock_is_sent_as_file() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)
    code = "```\n" + "\n".join(f"line {i}" for i in range(10)) + "\n```"

    await send_messages(channel, code)

    assert send.await_count == 1
    assert send.await_args is not None
    assert send.await_args.args == ()
    assert send.await_args.kwargs["file"].filename == "codeblock.txt"


async def test_view_is_attached_only_to_the_final_chunk() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)
    view = MagicMock()
    text = "a" * 1500 + "\n\n" + "b" * 1500

    await send_messages(channel, text, view=view)

    assert send.await_count == 2
    assert "view" not in send.await_args_list[0].kwargs
    assert send.await_args_list[1].kwargs["view"] is view


async def test_ephemeral_chunks_are_sent_as_ephemeral() -> None:
    webhook = AsyncMock()
    text = "a" * 1500 + "\n\n" + "b" * 1500

    await send_messages(webhook, text, ephemeral=True)

    assert webhook.send.await_count == 2
    assert all(call.kwargs["ephemeral"] is True for call in webhook.send.await_args_list)
    assert all(call.kwargs["allowed_mentions"].everyone is False for call in webhook.send.await_args_list)
