from typing import cast

from discord import AllowedMentions, Webhook
from discord.abc import Messageable
from discord.ui import View

from songbird.utils.text import split_message


async def send_messages(
    channel: Messageable | Webhook,
    message: str,
    *,
    view: View | None = None,
    ephemeral: bool = False,
) -> None:
    """Send split text, attaching an optional view to the final chunk."""
    chunks = split_message(message)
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
