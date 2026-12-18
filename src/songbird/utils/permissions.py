from collections.abc import Sequence

import discord
from discord import Interaction

from songbird.services.server_settings_validation import ChannelFact, log_channel_error


async def can_interact(interaction: Interaction, author_id: int | None = None) -> bool:
    """Allow only the user who owns the message to use its components.

    Pass `author_id` explicitly for messages that are not interaction responses (e.g. a plain channel send),
    since those carry no interaction metadata.
    """
    message = interaction.message
    if author_id is None and message is not None:
        metadata = message.interaction_metadata
        if metadata is not None:
            author_id = metadata.user.id
        else:
            legacy = message.interaction  # deprecated fallback for older payloads
            author_id = legacy.user.id if legacy is not None else None

    if author_id is None or interaction.user is None or interaction.user.id != author_id:
        await interaction.response.send_message("You do not have permission to interact with this", ephemeral=True)
        return False

    return True


def missing_channel_permissions(
    guild: discord.Guild,
    channel_id: int,
    required: Sequence[str],
) -> str | None:
    """Return a user-facing error for a channel the bot cannot log in, or None."""
    channel: discord.abc.GuildChannel | discord.Thread | None = guild.get_channel(channel_id)
    if channel is None:
        channel = guild.get_channel_or_thread(channel_id)

    if channel is None:
        return log_channel_error(channel_id, None, required)

    if isinstance(channel, (discord.TextChannel, discord.Thread)):
        if guild.me is None:  # pyright: ignore[reportUnnecessaryComparison]
            return "I'm not a member of this server."
        required_permissions = list(required)
        if isinstance(channel, discord.Thread) and "send_messages" in required_permissions:
            required_permissions.remove("send_messages")
            required_permissions.append("send_messages_in_threads")
        perms = channel.permissions_for(guild.me)
        missing = tuple(permission for permission in required_permissions if not getattr(perms, permission))
        fact = ChannelFact(
            id=channel_id,
            label=f"<#{channel_id}>",
            text_like=True,
            is_thread=isinstance(channel, discord.Thread),
            archived=getattr(channel, "archived", False),
            locked=getattr(channel, "locked", False),
            missing_permissions=missing,
        )
        return log_channel_error(channel_id, fact, required)

    fact = ChannelFact(
        id=channel_id,
        label=f"<#{channel_id}>",
        text_like=False,
        is_thread=False,
        archived=False,
        locked=False,
        missing_permissions=(),
    )
    return log_channel_error(channel_id, fact, required)
