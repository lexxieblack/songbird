from contextlib import suppress

import discord
from discord import AllowedMentions, DeletedReferencedMessage, DMChannel, HTTPException, Message, TextChannel, Thread

from songbird.bot import SongbirdBot
from songbird.db.models.chat.conversation import ConversationScope
from songbird.listeners.common import send_messages
from songbird.models.conversation import ChatResult, ChatSource, ConversationContext
from songbird.ui.views.memory import MemoryButtonView
from songbird.utils.discord import create_attachment_files
from songbird.utils.logging import get_logger

logger = get_logger(__name__)


async def _resolve_reference(message: Message) -> Message | DeletedReferencedMessage | None:
    if not message.reference:
        return None

    referred_message = message.reference.resolved
    if referred_message is None and message.reference.message_id is not None:
        # Not in the cache (e.g. the bot restarted); fetch it so the reply is not silently lost.
        with suppress(HTTPException):
            referred_message = await message.channel.fetch_message(message.reference.message_id)
    return referred_message


def _should_resolve_reference(bot: SongbirdBot, message: Message) -> bool:
    """Cheap gate: only fetch a referenced message when it could actually be for Songbird."""
    if message.author.bot or not (message.content.strip() or message.attachments):
        return False

    if isinstance(message.channel, DMChannel):
        return True

    if not isinstance(message.channel, (TextChannel, Thread)) or message.guild is None or bot.user is None:
        return False

    if bot.user in message.mentions:
        return True

    reference = message.reference
    if reference is None:
        return False

    resolved = reference.resolved
    if isinstance(resolved, Message):
        return resolved.author.id == bot.user.id
    # Unresolved messages need a fetch to learn the author. A deleted reference is
    # unknown too, but is treated as irrelevant even after resolution, so do not fetch it.
    return resolved is None


async def _is_message_relevant(
    bot: SongbirdBot,
    message: Message,
    reference: Message | DeletedReferencedMessage | None,
) -> bool:
    if message.author.bot or not (message.content.strip() or message.attachments):
        # Ignore own messages and empty messages without attachments
        return False

    is_dm = isinstance(message.channel, DMChannel)
    is_guild = isinstance(message.channel, (TextChannel, Thread))

    if is_dm:
        return not await bot.services.management.is_user_banned(message.author.id)

    if not is_guild or message.guild is None or bot.user is None:
        return False

    mentioned = bot.user in message.mentions
    if not mentioned:
        return False

    if await bot.services.management.is_guild_banned(message.guild.id):
        await message.guild.leave()
        return False
    if await bot.services.management.is_user_banned(message.author.id):
        return False

    settings = await bot.services.server_settings.get(message.guild.id)
    inline_mention = f"<@{bot.user.id}>" in message.content or f"<@!{bot.user.id}>" in message.content
    is_reply_to_bot = isinstance(reference, Message) and reference.author.id == bot.user.id
    if inline_mention and settings.ai.mention_enabled:
        return True
    return is_reply_to_bot and settings.ai.reply_enabled


async def _get_reply_context(
    message: Message,
    user_message: str,
    referred_message: Message | DeletedReferencedMessage | None,
) -> str:
    if not message.reference:
        return user_message

    user_message = (
        f"Message from {message.author.display_name} (ID: {message.author.id}, Username: {message.author.name}):"
        "<message>"
        f"{user_message}"
        "</message>"
    )

    if isinstance(referred_message, Message):
        user_message = user_message + (
            f"In reply to {referred_message.author.display_name}'s message (ID: {referred_message.author.id}, Username: {referred_message.author.name}):"
            "<reply_message>"
            f"{referred_message.content}"
            "</reply_message>"
        )
    elif isinstance(referred_message, DeletedReferencedMessage):
        user_message = user_message + "In reply to a deleted message"
    else:
        user_message = user_message + "In reply to a message that is no longer available"

    return user_message


async def _handle_dm_message(
    bot: SongbirdBot,
    message: Message,
    user_message: str,
    uploads: list[discord.Attachment],
) -> ChatResult | None:
    if not user_message.strip() and not uploads:
        return None

    logger.info(
        "Message is DM",
        user_id=message.author.id,
        username=message.author.name,
        display_name=message.author.display_name,
    )

    await message.channel.trigger_typing()
    context = ConversationContext(
        user_id=message.author.id,
        username=message.author.name,
        display_name=message.author.display_name,
        channel_name=f"DM with {message.author.name}",
        scope=ConversationScope.USER,
        source=ChatSource.DM,
    )

    try:
        return await bot.services.chat.reply(context=context, message=user_message, uploads=uploads)
    except Exception:
        logger.exception("DM chat failed", user_id=message.author.id, username=message.author.name)
    return None


async def _handle_guild_message(
    bot: SongbirdBot,
    message: Message,
    user_message: str,
    source: ChatSource,
    uploads: list[discord.Attachment],
) -> ChatResult | None:
    if not user_message.strip() and not uploads:
        return None

    logger.info(
        "Message is in guild",
        user_id=message.author.id,
        username=message.author.name,
        guild_name=message.guild.name if message.guild else None,
    )

    await message.channel.trigger_typing()
    context = ConversationContext(
        user_id=message.author.id,
        username=message.author.name,
        display_name=message.author.display_name,
        guild_id=message.guild.id if message.guild else None,
        guild_name=message.guild.name if message.guild else None,
        channel_name=message.channel.name,  # type: ignore[union-attr]
        scope=ConversationScope.GUILD,
        source=source,
    )

    try:
        return await bot.services.chat.reply(context=context, message=user_message, uploads=uploads)
    except Exception:
        logger.exception("Guild chat failed", user_id=message.author.id, username=message.author.name)
    return None


def load_chat(bot: SongbirdBot) -> None:
    @bot.listen()
    async def on_message(message: Message) -> None:
        if not _should_resolve_reference(bot, message):
            return

        reference = await _resolve_reference(message)
        if not await _is_message_relevant(bot, message, reference):
            return

        logger.info("Message received", user_id=message.author.id, username=message.author.name, content=message.content)

        user_message = message.content
        if bot.user is not None:
            user_message = user_message.replace(f"<@{bot.user.id}>", bot.user.display_name)
            user_message = user_message.replace(f"<@!{bot.user.id}>", bot.user.display_name)

        user_message = await _get_reply_context(message, user_message, reference)

        uploads = list(message.attachments)
        if isinstance(reference, Message) and bot.user is not None and reference.author.id != bot.user.id:
            uploads.extend(reference.attachments)

        if isinstance(message.channel, DMChannel):
            response = await _handle_dm_message(bot, message, user_message, uploads)
        else:
            is_reply_to_bot = isinstance(reference, Message) and bot.user is not None and reference.author.id == bot.user.id
            response = await _handle_guild_message(
                bot,
                message,
                user_message,
                ChatSource.REPLY if is_reply_to_bot else ChatSource.MENTION,
                uploads,
            )

        if not response or not response.text:
            logger.info("No response generated", user_id=message.author.id, username=message.author.name)
            await message.channel.send("My neural pathways got a bit scrambled.", allowed_mentions=AllowedMentions.none())
            return

        logger.info(
            "Response received",
            user_id=message.author.id,
            username=message.author.name,
            response_length=len(response.text),
        )

        try:
            view = (
                MemoryButtonView(response.memory_id, message.author.id, bot.services.memory)
                if response.memory_id is not None
                else None
            )
            await send_messages(
                message.channel,
                response.text,
                files=create_attachment_files(response.attachments),
                view=view,
            )
            logger.info("Response sent successfully", user_id=message.author.id, username=message.author.name)
        except Exception:
            logger.exception("Response send failed", user_id=message.author.id, username=message.author.name)
            await message.channel.send(
                "I couldn't deliver my full reply. Please try again.", allowed_mentions=AllowedMentions.none()
            )
