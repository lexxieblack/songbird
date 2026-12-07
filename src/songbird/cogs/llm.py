from typing import TYPE_CHECKING

import discord

from songbird.cogs.base import BaseCog
from songbird.commands.llm.handler import LLMHandler
from songbird.db.models.chat.conversation import ConversationScope
from songbird.db.models.registry.user_settings import UpdateUserSettings
from songbird.listeners.common import send_messages
from songbird.models.conversation import ChatSource, ConversationContext
from songbird.ui.views.memory import MemoryButtonView
from songbird.utils.text import truncate_text

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot


class LLMCog(BaseCog):
    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__(bot)

        self.summary_handler = LLMHandler(
            self.services.llm,
            self.settings.llm.summary_system_prompt,
            empty_result=None,
            error_result="Error: failed to generate summary",
        )
        self.quickchat_handler = LLMHandler(self.services.llm, self.settings.llm.quickchat_system_prompt)

        self.logger.debug("LLM handlers initialized")

    @discord.slash_command(
        name="summary",
        description="Summarise text or content from a URL",
    )
    async def summary(
        self,
        ctx: discord.ApplicationContext,
        text: str | None = discord.Option(str, description="The text to summarise", required=False, default=None),  # type: ignore[assignment]
    ) -> None:
        await ctx.defer()

        self.logger.info("Summary command", user_id=ctx.author.id, username=ctx.author.name, text=text)

        try:
            summary_result = await self.summary_handler.generate(text or "")
            if not summary_result:
                await ctx.delete()
                return

            await ctx.followup.send(truncate_text(summary_result, 2000), allowed_mentions=discord.AllowedMentions.none())
            self.logger.info("Summary success", user_id=ctx.author.id, username=ctx.author.name)

        except Exception as e:
            self.logger.exception("Summarization failed", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Summarization failed.")

    @discord.slash_command(
        name="quickchat",
        description="Ask a quick question",
    )
    async def quickchat(
        self,
        ctx: discord.ApplicationContext,
        question: str = discord.Option(str, description="The question to ask"),  # type: ignore[assignment]
    ) -> None:
        await ctx.defer()

        self.logger.info("Quickchat command", user_id=ctx.author.id, username=ctx.author.name, question=question)

        try:
            answer = await self.quickchat_handler.generate(question)
            await send_messages(ctx.followup, answer or "")
            self.logger.info("Quickchat success", user_id=ctx.author.id, username=ctx.author.name)

        except Exception as e:
            self.logger.exception("Quickchat failed", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Quickchat failed.")

    @discord.slash_command(
        name="chat",
        description="Chat with Songbird — works in DMs too",
    )
    async def chat(
        self,
        ctx: discord.ApplicationContext,
        message: str = discord.Option(str, description="The message to send to Songbird"),  # type: ignore[assignment]
    ) -> None:
        user_settings = await self.services.user_settings.get(ctx.author.id)
        ephemeral = ctx.guild is not None and user_settings.chat_ephemeral
        await ctx.defer(ephemeral=ephemeral)

        self.logger.info("Chat command", user_id=ctx.author.id, username=ctx.author.name, message=message)

        if not message.strip():
            await ctx.delete()
            return

        try:
            if isinstance(ctx.channel, discord.DMChannel):
                channel_name = f"DM with {ctx.author.name}"
            else:
                channel_name = getattr(ctx.channel, "name", None) or "channel"

            context = ConversationContext(
                user_id=ctx.author.id,
                username=ctx.author.name,
                display_name=ctx.author.display_name,
                guild_id=ctx.guild.id if ctx.guild else None,
                guild_name=ctx.guild.name if ctx.guild else None,
                channel_name=channel_name,
                scope=ConversationScope.USER,
                source=ChatSource.COMMAND,
            )

            result = await self.services.chat.reply(context=context, message=message)

            if result.text:
                view = (
                    MemoryButtonView(result.memory_id, ctx.author.id, self.services.memory)
                    if result.memory_id is not None
                    else None
                )
                await send_messages(ctx.followup, result.text, view=view, ephemeral=ephemeral)
                self.logger.info("Chat success", user_id=ctx.author.id, username=ctx.author.name)
                await self._maybe_send_chat_hint(ctx, user_settings.chat_hint_seen)
            else:
                await ctx.delete()

        except Exception as e:
            self.logger.exception("Chat failed", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Chat failed.")

    async def _maybe_send_chat_hint(
        self,
        ctx: discord.ApplicationContext,
        hint_seen: bool,
    ) -> None:
        if hint_seen:
            return

        try:
            await ctx.followup.send(
                "Heads up: `/chat` replies are private by default in servers. You can change that in `/user-settings` → AI.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            await self.services.user_settings.update(ctx.author.id, UpdateUserSettings(chat_hint_seen=True))
        except Exception as e:
            self.logger.exception("Chat hint failed", user_id=ctx.author.id, username=ctx.author.name, error=e)


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(LLMCog(bot))
