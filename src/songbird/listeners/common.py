from collections.abc import Sequence
from typing import Any, cast

from discord import AllowedMentions, File, Webhook
from discord.abc import Messageable
from discord.ui import View

from songbird.utils.discord import create_file_text
from songbird.utils.text import split_message

_OVERFLOW_NOTE = "The reply was too long to split, so here it is as a file."


async def _send(
    channel: Messageable | Webhook,
    *,
    content: str | None = None,
    files: Sequence[File] | None = None,
    view: View | None = None,
    ephemeral: bool = False,
) -> None:
    """One send path for channels and interaction webhooks."""
    kwargs: dict[str, Any] = {"allowed_mentions": AllowedMentions.none()}
    if files:
        kwargs["files"] = list(files)
    if view is not None:
        kwargs["view"] = view

    if ephemeral:
        kwargs["ephemeral"] = True
        target: Messageable | Webhook = cast(Webhook, channel)
    else:
        target = cast(Messageable, channel)

    if content is not None:
        await target.send(content, **kwargs)
    else:
        await target.send(**kwargs)


async def send_messages(
    channel: Messageable | Webhook,
    message: str,
    *,
    files: Sequence[File] | None = None,
    view: View | None = None,
    ephemeral: bool = False,
    max_chunks: int | None = None,
) -> None:
    """Send split text, attaching explicit files and an optional view to the final chunk.

    User-install interactions may only send five followups, so pass `max_chunks` there. When the
    reply needs more, it is sent whole as a text file instead of failing on the sixth followup.
    Files the model attached go out with the last message, so the caption and its attachments stay
    together.
    """
    explicit = list(files or [])
    chunks = split_message(message)

    # A text chunk followed by file chunks goes out as one message, so a caption keeps its file.
    messages: list[tuple[str | None, list[File]]] = []
    for chunk in chunks:
        if isinstance(chunk, str):
            if messages and messages[-1][0] is None:
                messages[-1] = (chunk, messages[-1][1])
            else:
                messages.append((chunk, []))
        elif messages:
            messages[-1][1].append(chunk)
        else:
            messages.append((None, [chunk]))

    if max_chunks is not None and len(messages) > max_chunks:
        overflow = [create_file_text(message, "reply.txt"), *explicit]
        await _send(channel, content=_OVERFLOW_NOTE, files=overflow, view=view, ephemeral=ephemeral)
        return

    if not messages:
        if explicit:
            await _send(channel, files=explicit, view=view, ephemeral=ephemeral)
        return

    for index, (content, attached) in enumerate(messages):
        last = index == len(messages) - 1
        attached_files = [*attached, *explicit] if last else attached
        await _send(
            channel,
            content=content,
            files=attached_files or None,
            view=view if last else None,
            ephemeral=ephemeral,
        )
