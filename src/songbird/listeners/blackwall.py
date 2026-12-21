import contextlib

import discord
from cachetools import TTLCache

from songbird.bot import SongbirdBot
from songbird.db.models.management.blackwall import BlackwallPunishment, UpdateBlackwall
from songbird.ui.views.blackwall.log import BlackwallLogView
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

_WARN_COOLDOWN_SECONDS = 300
_warn_cooldown = TTLCache[tuple[int, int], bool](maxsize=1024, ttl=_WARN_COOLDOWN_SECONDS)


def load_blackwall_listener(bot: SongbirdBot) -> None:
    @bot.listen()
    async def on_message(message: discord.Message) -> None:
        if not message.guild or message.author.bot:
            return

        author = message.author
        if not isinstance(author, discord.Member):
            return

        guild_id = message.guild.id
        channel_id = message.channel.id

        blackwall = await bot.services.blackwall.find(guild_id)
        if blackwall is None or blackwall.channel_id != channel_id:
            return

        if author.guild_permissions.administrator:
            return

        whitelisted = set(blackwall.whitelisted_roles)
        if whitelisted and any(role.id in whitelisted for role in author.roles):
            return

        logger.info(
            "Blackwall triggered",
            guild_id=guild_id,
            channel_id=channel_id,
            user_id=author.id,
            username=author.name,
            punishment=blackwall.punishment.value,
        )

        with contextlib.suppress(discord.Forbidden, discord.HTTPException):
            if blackwall.log_channel_id and isinstance(channel := bot.get_channel(blackwall.log_channel_id), discord.TextChannel):
                view = BlackwallLogView(member=author, message=message)
                await channel.send(view=view, allowed_mentions=discord.AllowedMentions.none())

        punished = await _apply_punishment(author, message.guild, blackwall.punishment)

        if punished:
            try:
                await bot.services.blackwall.record_punishment(
                    target_id=author.id,
                    guild_id=guild_id,
                    channel_id=channel_id,
                    punishment=blackwall.punishment,
                )
            except Exception:
                # Bookkeeping failure must not leave the triggering message in the honeypot.
                logger.exception(
                    "Blackwall: failed to record punishment", guild_id=guild_id, user_id=author.id, username=author.name
                )

        with contextlib.suppress(discord.NotFound):
            try:
                await message.delete()
            except discord.HTTPException:
                logger.exception(
                    "Blackwall: failed to delete the triggering message",
                    guild_id=guild_id,
                    channel_id=channel_id,
                    user_id=author.id,
                    username=author.name,
                )

    @bot.listen()
    async def on_guild_channel_delete(channel: discord.abc.GuildChannel) -> None:
        guild_id = channel.guild.id
        try:
            blackwall = await bot.services.blackwall.find(guild_id)
            if blackwall is None:
                return

            updated = blackwall
            if updated.channel_id == channel.id:
                updated = await bot.services.blackwall.update(guild_id, UpdateBlackwall(channel_id=None))
            if updated.log_channel_id == channel.id:
                await bot.services.blackwall.update(guild_id, UpdateBlackwall(log_channel_id=None))
        except Exception:
            logger.exception("Failed to clear deleted blackwall channel", guild_id=guild_id, channel_id=channel.id)

    @bot.listen()
    async def on_guild_role_delete(role: discord.Role) -> None:
        guild_id = role.guild.id
        try:
            blackwall = await bot.services.blackwall.find(guild_id)
            if blackwall is None or role.id not in blackwall.whitelisted_roles:
                return

            remaining = tuple(role_id for role_id in blackwall.whitelisted_roles if role_id != role.id)
            await bot.services.blackwall.update(guild_id, UpdateBlackwall(whitelisted_roles=remaining))
        except Exception:
            logger.exception("Failed to clear deleted blackwall role", guild_id=guild_id, role_id=role.id)


async def _apply_punishment(author: discord.Member, guild: discord.Guild, punishment: BlackwallPunishment) -> bool:
    if punishment is BlackwallPunishment.WARN:
        return await _apply_warn(author, guild)

    if punishment is BlackwallPunishment.KICK:
        try:
            await author.kick(reason="Blackwall honeypot - unauthorised bot detection")
        except discord.Forbidden:
            logger.warning("Blackwall: missing kick permission", guild_id=guild.id, user_id=author.id, username=author.name)
        except discord.HTTPException as e:
            logger.exception(
                "Blackwall: failed to kick user", guild_id=guild.id, user_id=author.id, username=author.name, error=str(e)
            )
        else:
            return True
        return False

    if punishment is BlackwallPunishment.BAN:
        try:
            await author.ban(reason="Blackwall honeypot - unauthorised bot detection", delete_message_seconds=86400)
        except discord.Forbidden:
            logger.warning("Blackwall: missing ban permission", guild_id=guild.id, user_id=author.id, username=author.name)
        except discord.HTTPException as e:
            logger.exception(
                "Blackwall: failed to ban user", guild_id=guild.id, user_id=author.id, username=author.name, error=str(e)
            )
        else:
            return True
        return False

    return True


async def _apply_warn(author: discord.Member, guild: discord.Guild) -> bool:
    cooldown_key = (guild.id, author.id)
    if cooldown_key in _warn_cooldown:
        return False

    # Record the cooldown before the DM, so a user with closed DMs is not retried on every message.
    _warn_cooldown[cooldown_key] = True

    try:
        await author.send(
            f"**Warning from {guild.name}**\n"
            f"You posted in a channel that is for catching unauthorised bots.\n"
            f"Continued violations may result in a permanent ban."
        )
    except discord.Forbidden:
        logger.warning("Blackwall: could not DM user", guild_id=guild.id, user_id=author.id, username=author.name)
        return False
    except discord.HTTPException as e:
        logger.exception("Blackwall: failed to DM user", guild_id=guild.id, user_id=author.id, username=author.name, error=str(e))
        return False

    return True
