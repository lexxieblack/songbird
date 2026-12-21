from collections.abc import Sequence

import discord
from discord import Interaction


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

    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        return f"The configured channel <#{channel_id}> is not a text, news, or thread channel."

    if isinstance(channel, discord.Thread):
        if channel.archived:
            return f"The configured thread <#{channel_id}> is archived. Unarchive it and try again."
        if channel.locked:
            return f"The configured thread <#{channel_id}> is locked. Unlock it and try again."

    if guild.me is None:
        return "I'm not a member of this server."

    required_permissions = list(required)
    if isinstance(channel, discord.Thread) and "send_messages" in required_permissions:
        required_permissions.remove("send_messages")
        required_permissions.append("send_messages_in_threads")

    perms = channel.permissions_for(guild.me)
    missing = [permission for permission in required_permissions if not getattr(perms, permission)]
    if missing:
        names = ", ".join(permission.replace("_", " ").title() for permission in missing)
        return f"The bot is missing required permissions in <#{channel_id}>: {names}. Grant them and try again."
    return None
