import contextlib
import json
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

from songbird.cogs.base import BaseCog
from songbird.db.models.chat.user_memory import MemorySource
from songbird.db.models.registry.user_settings import UpdateUserSettings
from songbird.models.user_settings import UserSettings
from songbird.ui.custom_components import ConfirmView, generate_container
from songbird.ui.modals.memory import MemoryEditModal
from songbird.ui.views.memory import MemoryListView
from songbird.ui.views.user_settings import UserSettingsCategory, UserSettingsView
from songbird.utils.cooldown import check_cooldown
from songbird.utils.discord import create_file_text

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot


class UserSettingsCog(BaseCog):
    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__(bot)
        self._export_cooldown: commands.CooldownMapping = commands.CooldownMapping.from_cooldown(
            1, self.settings.llm.export_cooldown_seconds, commands.BucketType.user
        )

    @discord.slash_command(
        name="user-settings",
        description="Configure your personal Songbird settings",
    )
    async def user_settings(self, ctx: discord.ApplicationContext) -> None:
        await ctx.defer(ephemeral=True)

        try:
            settings = await self.services.user_settings.ensure(ctx.author.id)
            count = await self.services.memory.count(ctx.author.id)
        except Exception:
            self.logger.exception("Failed to load user settings", user_id=ctx.author.id, username=ctx.author.name)
            await self.send_error(ctx, "Failed to load your settings.")
            return

        view = self._render(ctx.author.id, settings, count, UserSettingsCategory.OVERVIEW)
        await ctx.followup.send(view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    def _render(self, user_id: int, settings: UserSettings, count: int, category: UserSettingsCategory) -> UserSettingsView:
        return UserSettingsView(
            settings,
            category,
            count,
            on_toggle=lambda interaction, field, value: self._toggle(interaction, user_id, field, value),
            on_select_category=lambda interaction, selected: self._refresh(interaction, user_id, selected),
            on_manage_memory=lambda interaction: self._show_memory(interaction, user_id),
            on_data_action=lambda interaction, action: self._data_action(interaction, user_id, action),
            author_id=user_id,
        )

    async def _refresh(self, interaction: discord.Interaction, user_id: int, category: UserSettingsCategory) -> None:
        await interaction.response.defer()
        try:
            settings = await self.services.user_settings.get(user_id)
            count = await self.services.memory.count(user_id)
        except Exception:
            self.logger.exception("Failed to refresh user settings", user_id=user_id)
            await interaction.followup.send("Failed to refresh your settings.", ephemeral=True)
            return
        await interaction.edit_original_response(view=self._render(user_id, settings, count, category))

    async def _toggle(self, interaction: discord.Interaction, user_id: int, field: str, value: bool) -> None:
        await interaction.response.defer()
        try:
            settings = await self.services.user_settings.update(user_id, UpdateUserSettings(**{field: value}))
            count = await self.services.memory.count(user_id)
        except Exception:
            self.logger.exception("Failed to update user setting", user_id=user_id, field=field)
            await interaction.followup.send("Failed to update that setting.", ephemeral=True)
            return
        await interaction.edit_original_response(view=self._render(user_id, settings, count, UserSettingsCategory.AI))

    async def _show_memory(self, interaction: discord.Interaction, user_id: int, page: int = 1) -> None:
        await interaction.response.defer()
        await self._edit_memory_list(interaction, user_id, page)

    async def _edit_memory_list(self, interaction: discord.Interaction, user_id: int, page: int) -> None:
        try:
            memories = await self.services.memory.list(user_id)
        except Exception:
            self.logger.exception("Failed to load memories", user_id=user_id)
            await interaction.followup.send("Failed to load your memories.", ephemeral=True)
            return
        await interaction.edit_original_response(
            view=MemoryListView(
                memories,
                page,
                on_page=lambda sub_interaction, selected_page: self._memory_page(sub_interaction, user_id, selected_page),
                on_edit=lambda sub_interaction, memory_id: self._memory_edit(sub_interaction, user_id, memory_id),
                on_add=lambda sub_interaction: self._memory_add(sub_interaction, user_id),
                on_forget_all=lambda sub_interaction: self._memory_forget_all(sub_interaction, user_id),
                on_back=lambda sub_interaction: self._refresh(sub_interaction, user_id, UserSettingsCategory.AI),
                author_id=user_id,
            )
        )

    async def _memory_page(self, interaction: discord.Interaction, user_id: int, page: int) -> None:
        await interaction.response.defer()
        await self._edit_memory_list(interaction, user_id, page)

    async def _memory_add(self, interaction: discord.Interaction, user_id: int) -> None:
        async def submit(modal_interaction: discord.Interaction, content: str) -> None:
            try:
                await self.services.memory.create(user_id, content, source=MemorySource.USER)
            except Exception:
                self.logger.exception("Failed to add memory", user_id=user_id)
                await modal_interaction.response.send_message("Failed to save that memory.", ephemeral=True)
                return
            await modal_interaction.response.send_message("Memory saved.", ephemeral=True)

        await interaction.response.send_modal(MemoryEditModal(None, submit, title="Add memory"))

    async def _memory_edit(self, interaction: discord.Interaction, user_id: int, memory_id: int) -> None:
        memory = await self.services.memory.find(memory_id, user_id)
        if memory is None:
            await interaction.response.send_message("That memory no longer exists.", ephemeral=True)
            return

        async def submit(modal_interaction: discord.Interaction, content: str) -> None:
            try:
                await self.services.memory.update(memory_id, user_id, content)
            except Exception:
                self.logger.exception("Failed to edit memory", user_id=user_id, memory_id=memory_id)
                await modal_interaction.response.send_message("Failed to update that memory.", ephemeral=True)
                return
            await modal_interaction.response.send_message("Memory updated.", ephemeral=True)

        await interaction.response.send_modal(MemoryEditModal(memory.content, submit))

    async def _memory_forget_all(self, interaction: discord.Interaction, user_id: int) -> None:
        async def confirm(confirm_interaction: discord.Interaction) -> None:
            await confirm_interaction.response.defer()
            try:
                deleted = await self.services.memory.delete_all(user_id)
            except Exception:
                self.logger.exception("Failed to delete all memories", user_id=user_id)
                await confirm_interaction.followup.send("Failed to delete your memories.", ephemeral=True)
                return
            await confirm_interaction.edit_original_response(
                view=_success_view("Memories forgotten", f"Deleted {deleted} memories.")
            )

        async def cancel(cancel_interaction: discord.Interaction) -> None:
            await cancel_interaction.response.defer()
            await self._edit_memory_list(cancel_interaction, user_id, 1)

        await interaction.response.edit_message(
            view=ConfirmView(
                prompt="### Forget all memories?",
                subtitle="This deletes every fact Songbird has saved about you.",
                confirm_callback=confirm,
                cancel_callback=cancel,
                confirm_label="Forget all",
            )
        )

    async def _data_action(self, interaction: discord.Interaction, user_id: int, action: str) -> None:
        if action == "export":
            if interaction.user is None:
                return
            try:
                await check_cooldown(self._export_cooldown, interaction.user, self.bot)
            except commands.CommandOnCooldown as e:
                await interaction.response.send_message(
                    f"Export is on cooldown. Try again in {round(e.retry_after, 1)} seconds.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer()
            try:
                data = await self.services.chat.export_data(user_id=user_id)
                file = create_file_text(json.dumps(data, indent=2), "songbird_data_export.json")
            except Exception:
                self.logger.exception("Failed to export user data", user_id=user_id)
                await interaction.followup.send("Failed to export your data.", ephemeral=True)
                return
            try:
                await interaction.followup.send(file=file, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                self.logger.exception("Failed to send user data export", user_id=user_id)
                with contextlib.suppress(discord.HTTPException):
                    await interaction.followup.send("I couldn't send your data export. Please try again.", ephemeral=True)
                return
            settings = await self.services.user_settings.get(user_id)
            count = await self.services.memory.count(user_id)
            await interaction.edit_original_response(view=self._render(user_id, settings, count, UserSettingsCategory.DATA))
            return

        prompts = {
            "reset": ("Reset conversation?", "This deletes your shared DM and `/chat` history. Discord messages stay.", "Reset"),
            "delete_last": ("Delete the last message?", "This removes the newest message from your shared conversation.", "Delete"),
            "erase": ("Erase everything?", "This deletes all of your stored data. This cannot be undone.", "Erase"),
        }
        prompt, subtitle, label = prompts[action]

        async def confirm(confirm_interaction: discord.Interaction) -> None:
            await confirm_interaction.response.defer()
            try:
                if action == "reset":
                    deleted = await self.services.chat.clear(user_id=user_id)
                    message = f"Deleted {deleted} messages."
                elif action == "delete_last":
                    deleted = await self.services.chat.delete_last(user_id=user_id)
                    message = "The last message was removed." if deleted else "There was no message to remove."
                else:
                    await self.services.management.erase_user(user_id)
                    self.services.user_settings.invalidate(user_id)
                    message = "Your stored data was erased."
            except Exception:
                self.logger.exception("Failed data action", user_id=user_id, action=action)
                await confirm_interaction.followup.send("That action failed.", ephemeral=True)
                return
            await confirm_interaction.edit_original_response(view=_success_view(prompt.rstrip("?"), message))

        async def cancel(cancel_interaction: discord.Interaction) -> None:
            await self._refresh(cancel_interaction, user_id, UserSettingsCategory.DATA)

        await interaction.response.edit_message(
            view=ConfirmView(
                prompt=f"### {prompt}",
                subtitle=subtitle,
                confirm_callback=confirm,
                cancel_callback=cancel,
                confirm_label=label,
            )
        )


def _success_view(title: str, description: str) -> discord.ui.DesignerView:
    view = discord.ui.DesignerView(timeout=60)
    view.add_item(generate_container(title=f"## {title}", subtitle=description, components=[]))
    return view


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(UserSettingsCog(bot))
