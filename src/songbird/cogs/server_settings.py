from collections.abc import Sequence
from typing import TYPE_CHECKING

import discord

from songbird.cogs.base import BaseCog
from songbird.db.models.registry.guild_settings_ai import UpdateGuildSettingsAI
from songbird.db.models.registry.guild_settings_logging import UpdateGuildSettingsLogging
from songbird.db.models.registry.guild_settings_roles import UpdateGuildSettingsRoles
from songbird.models.server_settings import ServerSettings
from songbird.ui.custom_components import ConfirmView
from songbird.ui.views.server_settings import ServerSettingsView, SettingsCategory
from songbird.utils.permissions import missing_channel_permissions

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot

_LOG_PERMISSIONS = ["view_channel", "send_messages", "embed_links", "attach_files"]


def validate_auto_roles(guild: discord.Guild, role_ids: Sequence[int]) -> str | None:
    """Return a user-facing reason the bot cannot assign these roles, or None."""
    if not role_ids:
        return None

    me = guild.me
    if not me.guild_permissions.manage_roles:
        return "I need the Manage Roles permission to assign auto-roles. Grant it and try again."

    roles = [guild.get_role(role_id) for role_id in role_ids]
    if any(role is None for role in roles):
        return "Some selected roles no longer exist. Reopen the panel and try again."

    unassignable = [
        role for role in roles if role is not None and (role.is_default() or role.managed or role.position >= me.top_role.position)
    ]
    if unassignable:
        mentions = ", ".join(role.mention for role in unassignable)
        return (
            "Songbird cannot assign these roles because they are above its highest role or managed by an integration: "
            f"{mentions}. Move them below Songbird's highest role or remove them."
        )
    return None


class ServerSettingsCog(BaseCog):
    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__(bot)

    @discord.slash_command(
        name="server-settings",
        description="Configure Songbird for this server",
        contexts={discord.InteractionContextType.guild},
        integration_types={discord.IntegrationType.guild_install},
        default_member_permissions=discord.Permissions(administrator=True),
    )
    async def server_settings(self, ctx: discord.ApplicationContext) -> None:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            await self.send_error(ctx, "This command can only be used in a server.", ephemeral=True)
            return

        if not ctx.author.guild_permissions.administrator:
            await ctx.respond("You do not have permission to use this command.", ephemeral=True)
            return

        guild = ctx.guild
        if self.bot.get_guild(guild.id) is None:
            await ctx.respond("This command only works in a server I've been added to.", ephemeral=True)
            return

        await ctx.defer(ephemeral=True)

        try:
            current = await self.services.server_settings.ensure(guild.id)
        except Exception:
            self.logger.exception("Failed to load server settings", guild_id=guild.id)
            await self.send_error(ctx, "Failed to load server settings.")
            return

        async def on_change_ai(interaction: discord.Interaction, field: str, value: bool) -> None:
            nonlocal current
            await interaction.response.defer()

            try:
                updated = await self.services.server_settings.update_ai(
                    guild.id,
                    UpdateGuildSettingsAI.model_validate({field: value}),
                )
            except Exception:
                self.logger.exception("Failed to update AI setting", guild_id=guild.id, field=field)
                await interaction.followup.send("Failed to update the setting.", ephemeral=True)
                await interaction.edit_original_response(view=_render(current, SettingsCategory.AI))
                return

            current = updated
            await interaction.edit_original_response(view=_render(current, SettingsCategory.AI))

        async def on_change_log_channel(
            interaction: discord.Interaction,
            field: str,
            channel_id: int | None,
        ) -> None:
            nonlocal current
            await interaction.response.defer()

            if channel_id is not None and (error := missing_channel_permissions(guild, channel_id, _LOG_PERMISSIONS)):
                await interaction.followup.send(error, ephemeral=True)
                await interaction.edit_original_response(view=_render(current, SettingsCategory.LOGGING))
                return

            try:
                updated = await self.services.server_settings.update_logging(
                    guild.id,
                    UpdateGuildSettingsLogging.model_validate({field: channel_id}),
                )
            except Exception:
                self.logger.exception("Failed to update log channel", guild_id=guild.id, field=field)
                await interaction.followup.send("Failed to update the log channel.", ephemeral=True)
                await interaction.edit_original_response(view=_render(current, SettingsCategory.LOGGING))
                return

            current = updated
            await interaction.edit_original_response(view=_render(current, SettingsCategory.LOGGING))

        async def on_change_ignored_channels(
            interaction: discord.Interaction,
            field: str,
            channel_ids: list[int],
        ) -> None:
            nonlocal current
            await interaction.response.defer()

            try:
                updated = await self.services.server_settings.update_logging(
                    guild.id,
                    UpdateGuildSettingsLogging.model_validate({field: tuple(channel_ids)}),
                )
            except Exception:
                self.logger.exception("Failed to update ignored channels", guild_id=guild.id, field=field)
                await interaction.followup.send("Failed to update the ignored channels.", ephemeral=True)
                await interaction.edit_original_response(view=_render(current, SettingsCategory.LOGGING))
                return

            current = updated
            await interaction.edit_original_response(view=_render(current, SettingsCategory.LOGGING))

        async def on_change_auto_roles(interaction: discord.Interaction, role_ids: list[int]) -> None:
            nonlocal current
            await interaction.response.defer()

            if error := validate_auto_roles(guild, role_ids):
                await interaction.followup.send(error, ephemeral=True)
                await interaction.edit_original_response(view=_render(current, SettingsCategory.ROLES))
                return

            try:
                updated = await self.services.server_settings.update_roles(
                    guild.id,
                    UpdateGuildSettingsRoles(auto_role_ids=tuple(role_ids)),
                )
            except Exception:
                self.logger.exception("Failed to update auto-roles", guild_id=guild.id)
                await interaction.followup.send("Failed to update the auto-roles.", ephemeral=True)
                await interaction.edit_original_response(view=_render(current, SettingsCategory.ROLES))
                return

            current = updated
            await interaction.edit_original_response(view=_render(current, SettingsCategory.ROLES))

        async def on_change_keep_roles(interaction: discord.Interaction, enabled: bool) -> None:
            nonlocal current

            async def apply(value: bool) -> bool:
                nonlocal current
                try:
                    updated = await self.services.server_settings.update_roles(
                        guild.id,
                        UpdateGuildSettingsRoles(keep_roles_enabled=value),
                    )
                except Exception:
                    self.logger.exception("Failed to update keep roles", guild_id=guild.id, enabled=value)
                    return False
                current = updated
                return True

            if enabled:
                await interaction.response.defer()
                if await apply(True):
                    await interaction.edit_original_response(view=_render(current, SettingsCategory.ROLES))
                else:
                    await interaction.followup.send("Failed to update role keeping.", ephemeral=True)
                return

            await interaction.response.defer()
            try:
                stored = await self.services.member_roles.count_for_guild(guild.id)
            except Exception:
                self.logger.exception("Failed to count stored role snapshots", guild_id=guild.id)
                await interaction.followup.send("Failed to load stored role snapshots.", ephemeral=True)
                return

            async def on_confirm(confirm_interaction: discord.Interaction) -> None:
                nonlocal current
                await confirm_interaction.response.defer()
                if not await apply(False):
                    await confirm_interaction.followup.send("Failed to turn off role keeping.", ephemeral=True)
                    return

                try:
                    await self.services.member_roles.forget_guild(guild.id)
                except Exception:
                    self.logger.exception("Failed to delete stored role snapshots", guild_id=guild.id)
                    await confirm_interaction.followup.send(
                        "Role keeping is off, but the stored snapshots could not be deleted.",
                        ephemeral=True,
                    )
                    await interaction.edit_original_response(view=_render(current, SettingsCategory.ROLES))
                    return

                await confirm_interaction.delete_original_response()
                await interaction.edit_original_response(view=_render(current, SettingsCategory.ROLES))

            snapshot_noun = "snapshot" if stored == 1 else "snapshots"
            await interaction.followup.send(
                view=ConfirmView(
                    prompt="### Turn off role keeping?",
                    subtitle=f"This permanently deletes {stored} stored role {snapshot_noun} for this server.",
                    confirm_label="Turn off",
                    confirm_callback=on_confirm,
                ),
                ephemeral=True,
            )

        async def on_select_category(interaction: discord.Interaction, category: SettingsCategory) -> None:
            await interaction.response.edit_message(view=_render(current, category))

        def _render(settings: ServerSettings, category: SettingsCategory) -> ServerSettingsView:
            return ServerSettingsView(
                settings,
                category,
                guild=guild,
                on_change_ai=on_change_ai,
                on_change_log_channel=on_change_log_channel,
                on_change_ignored_channels=on_change_ignored_channels,
                on_change_auto_roles=on_change_auto_roles,
                on_change_keep_roles=on_change_keep_roles,
                on_select_category=on_select_category,
                author_id=ctx.author.id,
            )

        await ctx.respond(
            view=_render(current, SettingsCategory.OVERVIEW),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(ServerSettingsCog(bot))
