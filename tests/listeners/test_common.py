"""`send_messages` splits replies and never pings anyone."""

from io import BytesIO
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from songbird.listeners.common import send_messages
from songbird.utils.discord import create_file_text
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
    assert send.await_args.kwargs["files"][0].filename == "codeblock.txt"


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


async def test_max_chunks_falls_back_to_a_single_file() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)
    text = "\n\n".join("a" * 1500 for _ in range(6))

    await send_messages(channel, text, max_chunks=5)

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.kwargs["files"][0].filename == "reply.txt"
    assert send.await_args.args[0].startswith("The reply was too long")


async def test_max_chunks_fallback_keeps_the_view() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)
    view = MagicMock()
    text = "\n\n".join("a" * 1500 for _ in range(6))

    await send_messages(channel, text, view=view, max_chunks=5)

    assert send.await_args is not None
    assert send.await_args.kwargs["view"] is view


async def test_max_chunks_fallback_is_ephemeral_on_a_webhook() -> None:
    webhook = AsyncMock()
    text = "\n\n".join("a" * 1500 for _ in range(6))

    await send_messages(webhook, text, ephemeral=True, max_chunks=5)

    webhook.send.assert_awaited_once()
    assert webhook.send.await_args is not None
    assert webhook.send.await_args.kwargs["ephemeral"] is True
    assert webhook.send.await_args.kwargs["files"][0].filename == "reply.txt"


async def test_explicit_files_attach_to_the_final_chunk() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)
    file = MagicMock()
    text = "a" * 1500 + "\n\n" + "b" * 1500

    await send_messages(channel, text, files=[file])

    assert "files" not in send.await_args_list[0].kwargs
    assert send.await_args_list[1].kwargs["files"] == [file]


async def test_files_only_reply_sends_one_message() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)
    file = MagicMock()

    await send_messages(channel, "", files=[file])

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.args == ()
    assert send.await_args.kwargs["files"] == [file]


async def test_overflow_sends_the_reply_file_and_the_attachments() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)
    text = "\n\n".join("a" * 1500 for _ in range(6))
    attachment = create_file_text("print('hi')", "script.py")

    await send_messages(channel, text, files=[attachment], max_chunks=5)

    send.assert_awaited_once()
    assert send.await_args is not None
    assert [file.filename for file in send.await_args.kwargs["files"]] == ["reply.txt", "script.py"]


async def test_caption_and_codeblock_go_out_in_one_message() -> None:
    send = AsyncMock()
    channel = make_channel(send=send)
    code = "```python\n" + "\n".join(f"x = {index}" for index in range(10)) + "\n```"

    await send_messages(channel, f"Here you go.\n\n{code}")

    send.assert_awaited_once()
    assert send.await_args is not None
    assert send.await_args.args[0] == "Here you go."
    file = send.await_args.kwargs["files"][0]
    assert file.filename == "codeblock.py"
    assert "```" not in cast(BytesIO, file.fp).getvalue().decode("utf-8")
