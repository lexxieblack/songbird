"""Auto-roles for humans on join, and cleanup when a configured role is deleted."""

import discord

from songbird.bot import SongbirdBot
from songbird.utils.logging import get_logger

logger = get_logger(__name__)


def load_roles_listener(bot: SongbirdBot) -> None:
    @bot.listen()
    async def on_member_join(member: discord.Member) -> None:
        if member.bot:
            return

        settings = await bot.services.server_settings.get(member.guild.id)
        role_ids = settings.roles.auto_role_ids
        if not role_ids:
            return

        me = member.guild.me
        if me is None:
            return

        for role_id in role_ids:
            role = member.guild.get_role(role_id)
            if role is None or role.is_default() or role.managed or role.position >= me.top_role.position:
                continue
            try:
                await member.add_roles(role, reason="Auto-role")
            except discord.Forbidden:
                logger.warning(
                    "Missing permission to assign auto-role",
                    guild_id=member.guild.id,
                    user_id=member.id,
                    username=member.name,
                    role_id=role_id,
                )
            except discord.NotFound:
                logger.debug(
                    "Auto-role or member no longer exists",
                    guild_id=member.guild.id,
                    user_id=member.id,
                    username=member.name,
                    role_id=role_id,
                )
            except discord.HTTPException:
                # Best-effort: one failed role must not block the rest of the list.
                logger.exception(
                    "Failed to assign auto-role",
                    guild_id=member.guild.id,
                    user_id=member.id,
                    username=member.name,
                    role_id=role_id,
                )

    @bot.listen()
    async def on_guild_role_delete(role: discord.Role) -> None:
        try:
            await bot.services.server_settings.clear_role(role.guild.id, role.id)
        except Exception:
            logger.exception("Failed to clear deleted auto-role", guild_id=role.guild.id, role_id=role.id)
