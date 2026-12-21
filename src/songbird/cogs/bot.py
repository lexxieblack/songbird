from typing import TYPE_CHECKING

import discord
from discord.commands import AutocompleteContext

from songbird import __version__
from songbird.changelog import load_changelog
from songbird.cogs.base import BOTH_APPS, BaseCog
from songbird.ui.modals.feedback import FeedbackModal
from songbird.ui.views.about import AboutView
from songbird.ui.views.changelog import ChangelogView
from songbird.ui.views.help import HelpView, build_docs, group_by_category, resolve
from songbird.ui.views.support import SupportView

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot


class BotCog(BaseCog):
    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__(bot)
        self.changelog_entries = load_changelog()
        if all(entry.version != __version__ for entry in self.changelog_entries):
            self.logger.warning("Current version missing from changelog", version=__version__)

        self.logger.debug("Bot cog initialized")

    async def help_autocomplete(self, ctx: AutocompleteContext) -> list[discord.OptionChoice]:
        typed = str(ctx.value or "").lower()
        docs = build_docs(self.bot.walk_application_commands())
        choices = [
            discord.OptionChoice(name=f"{group.category.label} (category)", value=group.category.label)
            for group in group_by_category(docs)
        ]
        choices += [discord.OptionChoice(name=doc.label, value=doc.name) for doc in docs]
        return [choice for choice in choices if typed in choice.name.lower()][:25]

    @discord.slash_command(name="help", description="Browse all bot commands", **BOTH_APPS)
    async def help(
        self,
        ctx: discord.ApplicationContext,
        query: str | None = discord.Option(  # type: ignore[assignment]
            str,
            description="Open a command or category directly",
            required=False,
            default=None,
            autocomplete=help_autocomplete,
        ),
    ) -> None:
        docs = build_docs(self.bot.walk_application_commands())
        view = HelpView(self.bot, docs, ctx.author.id) if not query else resolve(self.bot, docs, query, ctx.author.id)
        if view is None:
            await ctx.respond(
                "No command or category matches that.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
            )
            return
        await ctx.respond(view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @discord.slash_command(name="changelog", description="See what changed in each release", **BOTH_APPS)
    async def changelog(self, ctx: discord.ApplicationContext) -> None:
        view = ChangelogView(self.changelog_entries, author_id=ctx.author.id)
        await ctx.respond(view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @discord.slash_command(name="about", description="Get information about the bot", **BOTH_APPS)
    async def about(self, ctx: discord.ApplicationContext) -> None:
        main_view = AboutView(self.bot)
        await ctx.respond(view=main_view, allowed_mentions=discord.AllowedMentions.none())

    @discord.slash_command(name="support", description="Support Songbird with a tip", **BOTH_APPS)
    async def support(self, ctx: discord.ApplicationContext) -> None:
        await ctx.respond(view=SupportView(self.bot), allowed_mentions=discord.AllowedMentions.none())

    @discord.slash_command(name="feedback", description="Send feedback to the bot owner", **BOTH_APPS)
    async def feedback(self, ctx: discord.ApplicationContext) -> None:
        if self.settings.bot.feedback_channel_id is None:
            await ctx.respond("Feedback is disabled.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            return

        try:
            await ctx.response.send_modal(modal=FeedbackModal(self.services, self.bot))
        except Exception as e:
            self.logger.exception("Feedback failed", error=e)
            await ctx.respond("Feedback failed.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(BotCog(bot))
