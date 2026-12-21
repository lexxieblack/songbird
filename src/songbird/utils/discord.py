from collections.abc import Sequence
from io import BytesIO

import discord
from discord import File

from songbird.models.conversation import ChatAttachment


def create_file_text(text: str, name: str = "file.txt") -> File:
    return File(fp=BytesIO(text.encode("utf-8")), filename=name)


def create_attachment_files(attachments: Sequence[ChatAttachment]) -> list[File]:
    return [create_file_text(attachment.content, attachment.filename) for attachment in attachments]


def existing_channel_ids(guild: discord.Guild, channel_ids: Sequence[int]) -> list[int]:
    """Drop IDs of channels deleted while the bot was offline; Discord rejects stale defaults."""
    return [
        channel_id
        for channel_id in channel_ids
        if guild.get_channel(channel_id) is not None or guild.get_channel_or_thread(channel_id) is not None
    ]


def existing_channel_id(guild: discord.Guild, channel_id: int | None) -> int | None:
    if channel_id is None:
        return None
    found = existing_channel_ids(guild, [channel_id])
    return found[0] if found else None


def existing_roles(guild: discord.Guild, role_ids: Sequence[int]) -> list[discord.Role]:
    return [role for role_id in role_ids if (role := guild.get_role(role_id)) is not None]
