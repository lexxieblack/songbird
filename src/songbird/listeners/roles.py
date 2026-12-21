"""Auto-roles, rejoin role restoration, and role cleanup."""

from collections.abc import Sequence

import discord
from discord.ext import tasks

from songbird.bot import SongbirdBot
from songbird.listeners.member_events import is_ban
from songbird.utils.logging import get_logger

logger = get_logger(__name__)


def _assignable_roles(guild: discord.Guild, role_ids: Sequence[int]) -> list[discord.Role]:
    me = guild.me
    roles = []
    for role_id in role_ids:
        role = guild.get_role(role_id)
        if role is None or role.is_default() or role.managed or role.position >= me.top_role.position:
            continue
        roles.append(role)
    return roles


async def _add_roles_best_effort(member: discord.Member, roles: Sequence[discord.Role], *, reason: str) -> None:
    for role in roles:
        try:
            await member.add_roles(role, reason=reason)
        except discord.Forbidden:
            logger.warning(
                "Missing permission to assign role",
                guild_id=member.guild.id,
                user_id=member.id,
                username=member.name,
                role_id=role.id,
            )
        except discord.NotFound:
            logger.debug(
                "Role or member no longer exists",
                guild_id=member.guild.id,
                user_id=member.id,
                username=member.name,
                role_id=role.id,
            )
        except discord.HTTPException:
            # Best-effort: one failed role must not block the rest of the list.
            logger.exception(
                "Failed to assign role",
                guild_id=member.guild.id,
                user_id=member.id,
                username=member.name,
                role_id=role.id,
            )


def load_roles_listener(bot: SongbirdBot) -> None:
    async def _purge_expired() -> None:
        try:
            purged = await bot.services.member_roles.purge_expired()
        except Exception:
            logger.exception("Failed to purge expired role snapshots")
            return
        if purged:
            logger.info("Purged expired role snapshots", count=purged)

    @tasks.loop(hours=24)
    async def purge_loop() -> None:
        await _purge_expired()

    @bot.listen()
    async def on_ready() -> None:
        await _purge_expired()
        # on_ready fires again on reconnect; starting a running loop raises RuntimeError.
        if not purge_loop.is_running():
            purge_loop.start()

    @bot.listen()
    async def on_member_join(member: discord.Member) -> None:
        if member.bot:
            return

        settings = await bot.services.server_settings.get(member.guild.id)
        auto_roles = _assignable_roles(member.guild, settings.roles.auto_role_ids)
        if auto_roles:
            await _add_roles_best_effort(member, auto_roles, reason="Auto-role")

        if not settings.roles.keep_roles_enabled:
            return
        try:
            stored = await bot.services.member_roles.take(member.guild.id, member.id)
        except Exception:
            logger.exception(
                "Failed to load stored member roles",
                guild_id=member.guild.id,
                user_id=member.id,
                username=member.name,
            )
            return
        if not stored:
            return
        restored = _assignable_roles(member.guild, stored)
        if restored:
            await _add_roles_best_effort(member, restored, reason="Restore roles")

    @bot.listen()
    async def on_member_remove(member: discord.Member) -> None:
        if member.bot:
            return

        settings = await bot.services.server_settings.get(member.guild.id)
        if not settings.roles.keep_roles_enabled:
            return
        if await is_ban(member.guild.id, member.id):
            return

        role_ids = tuple(role.id for role in member.roles if not role.is_default() and not role.managed)
        if not role_ids:
            return

        try:
            await bot.services.member_roles.record(member.guild.id, member.id, role_ids)
        except Exception:
            logger.exception(
                "Failed to store member roles",
                guild_id=member.guild.id,
                user_id=member.id,
                username=member.name,
            )

    @bot.listen()
    async def on_guild_role_delete(role: discord.Role) -> None:
        try:
            await bot.services.server_settings.clear_role(role.guild.id, role.id)
        except Exception:
            logger.exception("Failed to clear deleted auto-role", guild_id=role.guild.id, role_id=role.id)
