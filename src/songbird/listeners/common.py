from typing import cast

from discord import AllowedMentions, Webhook
from discord.abc import Messageable
from discord.ui import View

from songbird.utils.discord import create_file_text
from songbird.utils.text import split_message

_OVERFLOW_NOTE = "The reply was too long to split, so here it is as a file."


async def send_messages(
    channel: Messageable | Webhook,
    message: str,
    *,
    view: View | None = None,
    ephemeral: bool = False,
    max_chunks: int | None = None,
) -> None:
    """Send split text, attaching an optional view to the final chunk.

    User-install interactions may only send five followups, so pass `max_chunks` there. When the
    reply needs more, it is sent whole as a text file instead of failing on the sixth followup.
    """
    chunks = split_message(message)
    if max_chunks is not None and len(chunks) > max_chunks:
        file = create_file_text(message, "reply.txt")
        if ephemeral:
            webhook = cast(Webhook, channel)
            if view is not None:
                await webhook.send(
                    content=_OVERFLOW_NOTE,
                    file=file,
                    allowed_mentions=AllowedMentions.none(),
                    ephemeral=True,
                    view=view,
                )
            else:
                await webhook.send(
                    content=_OVERFLOW_NOTE,
                    file=file,
                    allowed_mentions=AllowedMentions.none(),
                    ephemeral=True,
                )
        elif view is not None:
            await channel.send(content=_OVERFLOW_NOTE, file=file, allowed_mentions=AllowedMentions.none(), view=view)
        else:
            await channel.send(content=_OVERFLOW_NOTE, file=file, allowed_mentions=AllowedMentions.none())
        return

    for index, chunk in enumerate(chunks):
        attach = index == len(chunks) - 1
        if isinstance(chunk, str):
            if ephemeral:
                webhook = cast(Webhook, channel)
                if attach and view is not None:
                    await webhook.send(chunk, allowed_mentions=AllowedMentions.none(), ephemeral=True, view=view)
                else:
                    await webhook.send(chunk, allowed_mentions=AllowedMentions.none(), ephemeral=True)
            elif attach and view is not None:
                await channel.send(chunk, allowed_mentions=AllowedMentions.none(), view=view)
            else:
                await channel.send(chunk, allowed_mentions=AllowedMentions.none())
        else:
            if ephemeral:
                webhook = cast(Webhook, channel)
                if attach and view is not None:
                    await webhook.send(file=chunk, allowed_mentions=AllowedMentions.none(), ephemeral=True, view=view)
                else:
                    await webhook.send(file=chunk, allowed_mentions=AllowedMentions.none(), ephemeral=True)
            elif attach and view is not None:
                await channel.send(file=chunk, allowed_mentions=AllowedMentions.none(), view=view)
            else:
                await channel.send(file=chunk, allowed_mentions=AllowedMentions.none())
