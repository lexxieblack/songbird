from contextlib import suppress

from discord import AllowedMentions, DeletedReferencedMessage, DMChannel, HTTPException, Message, TextChannel, Thread

from songbird.bot import SongbirdBot
from songbird.listeners.common import send_messages
from songbird.models.conversation import ConversationContext
from songbird.utils.logging import get_logger

logger = get_logger(__name__)


async def _is_message_relevant(bot: SongbirdBot, message: Message) -> bool:
    if message.author.bot or not message.content:
        # Ignore own messages and empty messages
        return False

    is_dm = isinstance(message.channel, DMChannel)
    is_guild = isinstance(message.channel, (TextChannel, Thread))

    if is_dm:
        return not await bot.services.management.is_user_banned(message.author.id)

    if is_guild and bot.user and bot.user in message.mentions:
        if message.guild is None:
            return False
        if await bot.services.management.is_guild_banned(message.guild.id):
            await message.guild.leave()
            return False
        return not await bot.services.management.is_user_banned(message.author.id)

    return False


async def _get_reply_context(message: Message, user_message: str) -> str:
    if not message.reference:
        return user_message

    referred_message = message.reference.resolved
    if referred_message is None and message.reference.message_id is not None:
        # Not in the cache (e.g. the bot restarted); fetch it so the reply is not silently lost.
        with suppress(HTTPException):
            referred_message = await message.channel.fetch_message(message.reference.message_id)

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


async def _handle_dm_message(bot: SongbirdBot, message: Message, user_message: str) -> str | None:
    if not user_message.strip():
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
    )

    try:
        return await bot.services.chat.reply(context=context, message=user_message)
    except Exception:
        logger.exception("DM chat failed", user_id=message.author.id, username=message.author.name)
    return None


async def _handle_guild_message(bot: SongbirdBot, message: Message, user_message: str) -> str | None:
    if not user_message.strip():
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
    )

    try:
        return await bot.services.chat.reply(context=context, message=user_message)
    except Exception:
        logger.exception("Guild chat failed", user_id=message.author.id, username=message.author.name)
    return None


def load_chat(bot: SongbirdBot) -> None:
    @bot.listen()
    async def on_message(message: Message) -> None:
        if not await _is_message_relevant(bot, message):
            return

        logger.info("Message received", user_id=message.author.id, username=message.author.name, content=message.content)

        user_message = message.content
        if bot.user is not None:
            user_message = user_message.replace(f"<@{bot.user.id}>", bot.user.display_name)
            user_message = user_message.replace(f"<@!{bot.user.id}>", bot.user.display_name)

        user_message = await _get_reply_context(message, user_message)

        if isinstance(message.channel, DMChannel):
            response = await _handle_dm_message(bot, message, user_message)
        else:
            response = await _handle_guild_message(bot, message, user_message)

        if not response:
            logger.info("No response generated", user_id=message.author.id, username=message.author.name)
            await message.channel.send("My neural pathways got a bit scrambled.", allowed_mentions=AllowedMentions.none())
            return

        logger.info("Response received", user_id=message.author.id, username=message.author.name, response_length=len(response))

        try:
            await send_messages(message.channel, response)
            logger.info("Response sent successfully", user_id=message.author.id, username=message.author.name)
        except Exception:
            logger.exception("Response send failed", user_id=message.author.id, username=message.author.name)
            await message.channel.send(
                "I couldn't deliver my full reply. Please try again.", allowed_mentions=AllowedMentions.none()
            )
