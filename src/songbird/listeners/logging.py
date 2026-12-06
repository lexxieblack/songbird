"""Server moderation logs: members, messages, voice, and log-channel cleanup."""

import asyncio

import discord
from cachetools import TTLCache

from songbird.bot import SongbirdBot
from songbird.ui.logs import (
    attachment_names,
    bulk_deleted_embed,
    member_joined_embed,
    member_left_embed,
    message_deleted_embed,
    message_edited_embed,
    voice_state_embed,
)
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

# A ban and a member-remove can arrive in either order. Mark bans briefly and let
# the remove handler wait so the ban wins the label instead of logging "Left".
_BANNED: TTLCache[tuple[int, int], bool] = TTLCache(maxsize=4096, ttl=30)
_BAN_WAIT_SECONDS = 1.0

_THREAD_TYPES = {
    discord.ChannelType.public_thread,
    discord.ChannelType.private_thread,
    discord.ChannelType.news_thread,
}


def _is_ignored(channel: object, ignored_ids: list[int]) -> bool:
    """Whether a channel is on an ignore list; a thread inherits its parent channel's entry."""
    if not ignored_ids:
        return False
    if getattr(channel, "id", None) in ignored_ids:
        return True
    if getattr(channel, "type", None) in _THREAD_TYPES:
        return getattr(channel, "parent_id", None) in ignored_ids
    return False


def load_logging_listener(bot: SongbirdBot) -> None:
    @bot.listen()
    async def on_member_join(member: discord.Member) -> None:
        if bot.user is not None and member.id == bot.user.id:
            return

        settings = await bot.services.server_settings.get(member.guild.id)
        channel_id = settings.logging.member_log_channel_id
        if channel_id is None:
            return
        await _send(bot, member.guild.id, channel_id, member_joined_embed(member))

    @bot.listen()
    async def on_member_ban(guild: discord.Guild, user: discord.User) -> None:
        if bot.user is not None and user.id == bot.user.id:
            return
        _BANNED[(guild.id, user.id)] = True

    @bot.listen()
    async def on_member_remove(member: discord.Member) -> None:
        if bot.user is not None and member.id == bot.user.id:
            return

        settings = await bot.services.server_settings.get(member.guild.id)
        channel_id = settings.logging.member_log_channel_id
        if channel_id is None:
            return

        await asyncio.sleep(_BAN_WAIT_SECONDS)
        banned = _BANNED.pop((member.guild.id, member.id), False)
        await _send(bot, member.guild.id, channel_id, member_left_embed(member, banned=banned))

    @bot.listen()
    async def on_message_delete(message: discord.Message) -> None:
        guild = getattr(message, "guild", None)
        if guild is None:
            return
        author = getattr(message, "author", None)
        if author is not None and getattr(author, "bot", False):
            return
        if getattr(message, "webhook_id", None) is not None:
            return

        settings = await bot.services.server_settings.get(guild.id)
        channel_id = settings.logging.message_log_channel_id
        if (
            channel_id is None
            or getattr(message.channel, "id", None) == channel_id
            or _is_ignored(message.channel, settings.logging.message_log_ignored_channel_ids)
        ):
            return

        embed, file = message_deleted_embed(message)
        await _send(bot, guild.id, channel_id, embed, file)

    @bot.listen()
    async def on_message_edit(before: discord.Message, after: discord.Message) -> None:
        guild = getattr(after, "guild", None)
        if guild is None:
            return
        author = getattr(after, "author", None)
        if author is None or getattr(author, "bot", False):
            return
        if getattr(after, "webhook_id", None) is not None:
            return

        before_content = getattr(before, "content", None) or ""
        after_content = getattr(after, "content", None) or ""
        before_attachments = attachment_names(getattr(before, "attachments", None) or [])
        after_attachments = attachment_names(getattr(after, "attachments", None) or [])
        if before_content == after_content and before_attachments == after_attachments:
            return

        settings = await bot.services.server_settings.get(guild.id)
        channel_id = settings.logging.message_log_channel_id
        if (
            channel_id is None
            or getattr(after.channel, "id", None) == channel_id
            or _is_ignored(after.channel, settings.logging.message_log_ignored_channel_ids)
        ):
            return

        embed, file = message_edited_embed(before, after)
        await _send(bot, guild.id, channel_id, embed, file)

    @bot.listen()
    async def on_bulk_message_delete(messages: list[discord.Message]) -> None:
        if not messages:
            return

        guild = getattr(messages[0], "guild", None)
        channel = getattr(messages[0], "channel", None)
        if guild is None or channel is None:
            return

        settings = await bot.services.server_settings.get(guild.id)
        channel_id = settings.logging.message_log_channel_id
        if channel_id is None or channel.id == channel_id or _is_ignored(channel, settings.logging.message_log_ignored_channel_ids):
            return

        filtered = [
            message
            for message in messages
            if not getattr(getattr(message, "author", None), "bot", False) and getattr(message, "webhook_id", None) is None
        ]
        if not filtered:
            return

        embed, file = bulk_deleted_embed(channel, filtered)
        await _send(bot, guild.id, channel_id, embed, file)

    @bot.listen()
    async def on_voice_state_update(
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if bot.user is not None and member.id == bot.user.id:
            return
        if before.channel == after.channel:
            return

        settings = await bot.services.server_settings.get(member.guild.id)
        channel_id = settings.logging.voice_log_channel_id
        if channel_id is None:
            return

        ignored = settings.logging.voice_log_ignored_channel_ids
        if _is_ignored(before.channel, ignored) or _is_ignored(after.channel, ignored):
            return

        afk_channel = member.guild.afk_channel
        if afk_channel is not None and (before.channel == afk_channel or after.channel == afk_channel):
            return

        embed = voice_state_embed(member, before, after)
        if embed is not None:
            await _send(bot, member.guild.id, channel_id, embed)

    @bot.listen()
    async def on_guild_channel_delete(channel: discord.abc.GuildChannel) -> None:
        await _clear_channel(bot, channel.guild.id, channel.id)

    @bot.listen()
    async def on_thread_delete(thread: discord.Thread) -> None:
        await _clear_channel(bot, thread.guild.id, thread.id)


async def _clear_channel(bot: SongbirdBot, guild_id: int, channel_id: int) -> None:
    try:
        await bot.services.server_settings.clear_log_channel(guild_id, channel_id)
    except Exception:
        logger.exception("Failed to clear deleted log channel", guild_id=guild_id, channel_id=channel_id)


async def _send(
    bot: SongbirdBot,
    guild_id: int,
    channel_id: int,
    embed: discord.Embed,
    file: discord.File | None = None,
) -> None:
    channel = bot.get_channel(channel_id)
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        return

    try:
        if file is None:
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        else:
            await channel.send(embed=embed, file=file, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException):
        logger.debug("Failed to send moderation log", guild_id=guild_id, channel_id=channel_id)
