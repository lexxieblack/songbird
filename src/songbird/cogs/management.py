import contextlib
from collections.abc import Sequence
from typing import TYPE_CHECKING

import discord
import structlog
from discord.ext import commands

from songbird.cogs.base import BaseCog
from songbird.db.models.management.bot_settings import BotSettings, BotStatus, UpdateBotSettings
from songbird.db.models.management.exceptions import GuildBanAlreadyExistsError, UserBanAlreadyExistsError
from songbird.db.models.management.guild_ban import GuildBan
from songbird.db.models.management.user_ban import UserBan
from songbird.ui.views.bot_settings import BotSettingsView

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot

logger = structlog.get_logger(__name__)

# Embed descriptions stop at 4096 characters; 30 rows plus the overflow line stay well under it.
_MAX_BAN_ROWS = 30


def _parse_id(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


class ManagementCog(BaseCog):
    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__(bot)

        guild_id = bot.settings.bot.management_guild_id
        if guild_id:
            for cmd in self.get_commands():
                if isinstance(cmd, discord.ApplicationCommand):
                    cmd.guild_ids = [guild_id]

        self.logger.debug("Management commands initialized")

    @discord.slash_command(name="ban-user", description="Ban a user from using the bot")
    @commands.is_owner()
    async def ban_user(
        self,
        ctx: discord.ApplicationContext,
        user_id: str = discord.Option(str, description="User ID to ban"),  # type: ignore[assignment]
        reason: str | None = discord.Option(str, description="Reason for ban", required=False, default=None),  # type: ignore[assignment]
    ) -> None:
        await ctx.defer(ephemeral=True)

        uid = _parse_id(user_id)
        if uid is None:
            await self.send_error(ctx, "Invalid user ID.")
            return

        try:
            await self.services.management.ban_user(actor_id=ctx.author.id, user_id=uid, reason=reason)
        except UserBanAlreadyExistsError:
            await self.send_error(ctx, "User already banned.")
            return

        parts = [f"User **{uid}** banned."]
        if reason:
            parts.append(f"Reason: {reason}")
        await self.send_success(ctx, " ".join(parts), ephemeral=True)

    @discord.slash_command(name="unban-user", description="Unban a user from using the bot")
    @commands.is_owner()
    async def unban_user(
        self,
        ctx: discord.ApplicationContext,
        user_id: str = discord.Option(str, description="User ID to unban"),  # type: ignore[assignment]
    ) -> None:
        await ctx.defer(ephemeral=True)

        uid = _parse_id(user_id)
        if uid is None:
            await self.send_error(ctx, "Invalid user ID.")
            return

        if not await self.services.management.unban_user(actor_id=ctx.author.id, user_id=uid):
            await self.send_error(ctx, "User not found in ban list.")
            return

        await self.send_success(ctx, f"User **{uid}** unbanned.", ephemeral=True)

    async def _send_ban_list(
        self,
        ctx: discord.ApplicationContext,
        bans: Sequence[UserBan | GuildBan],
        noun: str,
    ) -> None:
        if not bans:
            await self.send_success(ctx, f"No {noun}s are currently banned.", ephemeral=True)
            return

        lines: list[str] = []
        for ban in bans[:_MAX_BAN_ROWS]:
            reason = f" — {ban.reason}" if ban.reason else ""
            ts = ban.created_at.strftime("%Y-%m-%d %H:%M UTC")
            lines.append(f"• **{getattr(ban, noun + '_id')}**{reason} (banned {ts})")
        if len(bans) > _MAX_BAN_ROWS:
            lines.append(f"... and {len(bans) - _MAX_BAN_ROWS} more")

        embed = discord.Embed(
            title=f"Banned {noun.title()}s",
            description="\n".join(lines),
            colour=discord.Color.red(),
        )
        await ctx.followup.send(embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @discord.slash_command(name="list-user-bans", description="List all banned users")
    @commands.is_owner()
    async def list_user_bans(
        self,
        ctx: discord.ApplicationContext,
    ) -> None:
        await ctx.defer(ephemeral=True)
        await self._send_ban_list(ctx, await self.services.management.list_user_bans(), "user")

    @discord.slash_command(name="ban-guild", description="Ban a guild from using the bot")
    @commands.is_owner()
    async def ban_guild(
        self,
        ctx: discord.ApplicationContext,
        guild_id: str = discord.Option(str, description="Guild ID to ban"),  # type: ignore[assignment]
        reason: str | None = discord.Option(str, description="Reason for ban", required=False, default=None),  # type: ignore[assignment]
    ) -> None:
        await ctx.defer(ephemeral=True)

        gid = _parse_id(guild_id)
        if gid is None:
            await self.send_error(ctx, "Invalid guild ID.")
            return

        try:
            await self.services.management.ban_guild(actor_id=ctx.author.id, guild_id=gid, reason=reason)
        except GuildBanAlreadyExistsError:
            await self.send_error(ctx, "Guild already banned.")
            return

        guild = self.bot.get_guild(gid)
        if guild is not None:
            with contextlib.suppress(discord.HTTPException, discord.Forbidden):
                await guild.leave()

        parts = [f"Guild **{gid}** banned."]
        if reason:
            parts.append(f"Reason: {reason}")
        await self.send_success(ctx, " ".join(parts), ephemeral=True)

    @discord.slash_command(name="unban-guild", description="Unban a guild from using the bot")
    @commands.is_owner()
    async def unban_guild(
        self,
        ctx: discord.ApplicationContext,
        guild_id: str = discord.Option(str, description="Guild ID to unban"),  # type: ignore[assignment]
    ) -> None:
        await ctx.defer(ephemeral=True)

        gid = _parse_id(guild_id)
        if gid is None:
            await self.send_error(ctx, "Invalid guild ID.")
            return

        if not await self.services.management.unban_guild(actor_id=ctx.author.id, guild_id=gid):
            await self.send_error(ctx, "Guild not found in ban list.")
            return

        await self.send_success(ctx, f"Guild **{gid}** unbanned.", ephemeral=True)

    @discord.slash_command(name="list-guild-bans", description="List all banned guilds")
    @commands.is_owner()
    async def list_guild_bans(
        self,
        ctx: discord.ApplicationContext,
    ) -> None:
        await ctx.defer(ephemeral=True)
        await self._send_ban_list(ctx, await self.services.management.list_guild_bans(), "guild")

    @discord.slash_command(name="bot-settings", description="View or change the bot's status and status message")
    @commands.is_owner()
    async def settings_panel(self, ctx: discord.ApplicationContext) -> None:
        await ctx.defer(ephemeral=True)

        try:
            stored = await self.services.bot_settings.ensure(self.settings.bot.status, self.settings.bot.activity)
        except Exception as e:
            self.logger.exception("Failed to load bot settings", error=e)
            await self.send_error(ctx, "Failed to load bot settings.")
            return

        async def on_change_status(interaction: discord.Interaction, status: BotStatus) -> None:
            await interaction.response.defer()

            try:
                updated = await self.services.bot_settings.update(UpdateBotSettings(status=status))
            except Exception as e:
                self.logger.exception("Failed to update bot status", status=status.value, error=e)
                await interaction.followup.send("Failed to update status.", ephemeral=True)
                return

            await self.bot.apply_presence(updated.status.value, updated.activity)
            await interaction.edit_original_response(view=_render(updated))

        async def on_submit_activity(interaction: discord.Interaction, activity: str | None) -> None:
            try:
                updated = await self.services.bot_settings.update(UpdateBotSettings(activity=activity))
            except Exception as e:
                self.logger.exception("Failed to update bot status message", error=e)
                await interaction.response.send_message("Failed to update the status message.", ephemeral=True)
                return

            await self.bot.apply_presence(updated.status.value, updated.activity)
            await interaction.response.edit_message(view=_render(updated))

        def _render(config: BotSettings) -> BotSettingsView:
            return BotSettingsView(
                status=config.status,
                activity=config.activity,
                on_change_status=on_change_status,
                on_submit_activity=on_submit_activity,
            )

        await ctx.respond(view=_render(stored), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(ManagementCog(bot))
