from collections.abc import Callable
from typing import Any, NamedTuple

import discord

from songbird.bot import SongbirdBot
from songbird.cogs.base import BaseCog
from songbird.config import Settings
from songbird.db.models.management.blackwall import Blackwall, BlackwallPunishment, UpdateBlackwall
from songbird.ui.views.blackwall.__main__ import BlackwallView
from songbird.utils.logging import get_logger

logger = get_logger(__name__)


class _Callbacks(NamedTuple):
    on_change_channel: Callable[[discord.Interaction, int | None], Any]
    on_change_log_channel: Callable[[discord.Interaction, int | None], Any]
    on_change_roles: Callable[[discord.Interaction, list[int]], Any]
    on_change_punishment: Callable[[discord.Interaction, BlackwallPunishment], Any]


class BlackwallCog(BaseCog):
    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__(bot)

    def _missing_channel_permissions(self, guild: discord.Guild, channel_id: int, required: list[str]) -> str | None:
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return f"The configured channel <#{channel_id}> is not a text channel."

        perms = channel.permissions_for(guild.me)
        missing = [p for p in required if not getattr(perms, p)]
        if missing:
            names = ", ".join(p.replace("_", " ").title() for p in missing)
            return f"The bot is missing required permissions in <#{channel_id}>: {names}. Grant them and try again."
        return None

    @discord.slash_command(
        name="blackwall",
        description="Manage the blackwall channel for this server",
        contexts={discord.InteractionContextType.guild},
        integration_types={discord.IntegrationType.guild_install},
        default_member_permissions=discord.Permissions(administrator=True),
    )
    async def blackwall(self, ctx: discord.ApplicationContext) -> None:
        blackwall_service = self.services.blackwall

        if not ctx.guild or not isinstance(ctx.author, discord.Member):
            await self.send_error(ctx, "This command can only be used in a server.", ephemeral=True)
            return

        if not ctx.author.guild_permissions.administrator:
            await ctx.respond("You do not have permission to use this command.", ephemeral=True)
            return

        await ctx.defer()

        guild_id = ctx.guild.id

        try:
            blackwall = await blackwall_service.find(guild_id)
            if not blackwall:
                blackwall = await blackwall_service.create(guild_id)
        except Exception as e:
            self.logger.exception("Failed to get blackwall config", guild_id=guild_id, error=e)
            await self.send_error(ctx, "Failed to check blackwall status.")
            return

        async def on_change_channel(interaction: discord.Interaction, channel_id: int | None) -> None:
            await interaction.response.defer()

            if channel_id is not None:
                if interaction.guild is None:
                    await interaction.followup.send("Could not determine the guild.", ephemeral=True)
                    return
                if error := self._missing_channel_permissions(
                    interaction.guild, channel_id, ["view_channel", "send_messages", "ban_members"]
                ):
                    await interaction.followup.send(error, ephemeral=True)
                    await interaction.edit_original_response(view=await _render(blackwall))
                    return

            try:
                updated = await blackwall_service.update(guild_id, UpdateBlackwall(channel_id=channel_id))
            except Exception as e:
                self.logger.exception("Failed to update blackwall channel", guild_id=guild_id, error=e)
                await interaction.followup.send("Failed to update blackwall channel.", ephemeral=True)
                return

            await interaction.edit_original_response(view=await _render(updated))

        async def on_change_log_channel(interaction: discord.Interaction, channel_id: int | None) -> None:
            await interaction.response.defer()

            if channel_id is not None:
                if interaction.guild is None:
                    await interaction.followup.send("Could not determine the guild.", ephemeral=True)
                    return
                if error := self._missing_channel_permissions(interaction.guild, channel_id, ["view_channel", "send_messages"]):
                    await interaction.followup.send(error, ephemeral=True)
                    await interaction.edit_original_response(view=await _render(blackwall))
                    return

            try:
                updated = await blackwall_service.update(guild_id, UpdateBlackwall(log_channel_id=channel_id))
            except Exception as e:
                self.logger.exception("Failed to update log channel", guild_id=guild_id, error=e)
                await interaction.followup.send("Failed to update log channel.", ephemeral=True)
                return

            await interaction.edit_original_response(view=await _render(updated))

        async def on_change_roles(interaction: discord.Interaction, roles: list[int]) -> None:
            await interaction.response.defer()

            try:
                updated = await blackwall_service.update(guild_id, UpdateBlackwall(whitelisted_roles=tuple(roles)))
            except Exception as e:
                self.logger.exception("Failed to update blackwall roles", guild_id=guild_id, error=e)
                await interaction.followup.send("Failed to update roles.", ephemeral=True)
                return

            await interaction.edit_original_response(view=await _render(updated))

        async def on_change_punishment(interaction: discord.Interaction, punishment: BlackwallPunishment) -> None:
            await interaction.response.defer()

            try:
                updated = await blackwall_service.update(guild_id, UpdateBlackwall(punishment=punishment))
            except Exception as e:
                self.logger.exception("Failed to update blackwall punishment", guild_id=guild_id, error=e)
                await interaction.followup.send("Failed to update punishment.", ephemeral=True)
                return

            await interaction.edit_original_response(view=await _render(updated))

        callbacks = _Callbacks(
            on_change_channel=on_change_channel,
            on_change_log_channel=on_change_log_channel,
            on_change_roles=on_change_roles,
            on_change_punishment=on_change_punishment,
        )

        async def _render(config: Blackwall) -> BlackwallView:
            count = await blackwall_service.count_punishments(guild_id)
            return _make_view(config, count, callbacks, self.settings)

        await ctx.respond(view=await _render(blackwall))


def _make_view(config: Blackwall, banned_count: int, callbacks: _Callbacks, settings: Settings) -> BlackwallView:
    return BlackwallView(
        channel_id=config.channel_id,
        log_channel_id=config.log_channel_id,
        roles=config.whitelisted_roles,
        banned_count=banned_count,
        punishment=config.punishment,
        on_change_channel=callbacks.on_change_channel,
        on_change_log_channel=callbacks.on_change_log_channel,
        on_change_roles=callbacks.on_change_roles,
        on_change_punishment=callbacks.on_change_punishment,
        settings=settings,
    )


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(BlackwallCog(bot))
