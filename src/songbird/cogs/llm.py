import asyncio
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import discord

from songbird.cogs.base import BOTH_APPS, BaseCog
from songbird.commands.llm.handler import LLMHandler
from songbird.db.models.chat.conversation import ConversationScope
from songbird.db.models.registry.user_settings import UpdateUserSettings
from songbird.listeners.common import send_messages
from songbird.models.attachments import AttachmentBatch
from songbird.models.conversation import ChatSource, ConversationContext
from songbird.models.llm import LLMSource
from songbird.services.file_tools import FileToolset
from songbird.ui.views.memory import MemoryButtonView
from songbird.ui.views.sources import SourceLinksView
from songbird.utils.discord import create_attachment_files
from songbird.utils.text import strip_attachment_fences

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot

_GROUNDING_REDIRECT_HOST = "vertexaisearch.cloud.google.com"


def _is_grounding_redirect(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (host == _GROUNDING_REDIRECT_HOST or host.endswith(f".{_GROUNDING_REDIRECT_HOST}"))


class LLMCog(BaseCog):
    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__(bot)

        self.summary_handler = LLMHandler(
            self.services.llm,
            self.settings.llm.summary_prompt_path,
            reload=self.settings.llm.reload_prompts,
            search_enabled=False,
            empty_result=None,
            error_result="Error: failed to generate summary",
        )
        self.quickchat_handler = LLMHandler(
            self.services.llm,
            self.settings.llm.quickchat_prompt_path,
            reload=self.settings.llm.reload_prompts,
        )

        self.logger.debug("LLM handlers initialized")

    @discord.slash_command(
        name="summary",
        description="Summarise text or content from a URL",
        **BOTH_APPS,
    )
    async def summary(
        self,
        ctx: discord.ApplicationContext,
        text: str | None = discord.Option(str, description="The text to summarise", required=False, default=None),  # type: ignore[assignment]
        attachment: discord.Attachment | None = discord.Option(  # type: ignore[assignment]
            discord.Attachment,
            description="A text file or image to summarise",
            required=False,
            default=None,
        ),
    ) -> None:
        await ctx.defer()

        self.logger.info("Summary command", user_id=ctx.author.id, username=ctx.author.name, text=text)

        try:
            attachments = await self._load_attachment(attachment)
            result = await self.summary_handler.generate(text or "", attachments=attachments)
            if result is None or not result.text.strip():
                await ctx.delete()
                return

            if result.urls_requested and result.url_context_attempted and not result.urls_read:
                await self.send_error(ctx, "I could not read that link.")
                return

            note = ""
            if result.failed_urls:
                missed = ", ".join(result.failed_urls[:3])
                extra = len(result.failed_urls) - 3
                suffix = f" and {extra} more" if extra > 0 else ""
                note = f"\n\n-# Could not read: {missed}{suffix}"

            body = result.text + note
            await send_messages(ctx.followup, body, max_chunks=self.followup_limit(ctx))
            self.logger.info("Summary success", user_id=ctx.author.id, username=ctx.author.name)

        except Exception as e:
            self.logger.exception("Summarization failed", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Summarization failed.")

    @discord.slash_command(
        name="quickchat",
        description="Ask a quick question",
        **BOTH_APPS,
    )
    async def quickchat(
        self,
        ctx: discord.ApplicationContext,
        question: str = discord.Option(str, description="The question to ask"),  # type: ignore[assignment]
        attachment: discord.Attachment | None = discord.Option(  # type: ignore[assignment]
            discord.Attachment,
            description="A text file or image to include",
            required=False,
            default=None,
        ),
    ) -> None:
        await ctx.defer()

        self.logger.info("Quickchat command", user_id=ctx.author.id, username=ctx.author.name, question=question)

        try:
            toolset = (
                FileToolset(
                    max_files=self.settings.llm.files_max_per_turn,
                    max_chars=self.settings.llm.files_max_chars,
                )
                if self.settings.llm.files_enabled
                else None
            )
            batch = await self._load_attachment(attachment)
            result = await self.quickchat_handler.generate(question, toolset=toolset, attachments=batch)
            attachments = toolset.attachments if toolset is not None else []
            text = strip_attachment_fences(
                result.text if result is not None else "",
                [attachment.content for attachment in attachments],
            ).strip()
            if not text and not attachments:
                await self.send_error(ctx, "I couldn't come up with an answer. Try again.", ephemeral=False)
                return
            sources = await self._resolve_sources(result.sources) if result is not None and result.sources else []
            view = SourceLinksView(sources) if sources else None
            await send_messages(
                ctx.followup,
                text,
                files=create_attachment_files(attachments),
                view=view,
                max_chunks=self.followup_limit(ctx),
            )
            self.logger.info("Quickchat success", user_id=ctx.author.id, username=ctx.author.name)

        except Exception as e:
            self.logger.exception("Quickchat failed", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Quickchat failed.")

    @discord.slash_command(
        name="chat",
        description="Chat with Songbird — works in DMs too",
        **BOTH_APPS,
    )
    async def chat(
        self,
        ctx: discord.ApplicationContext,
        message: str = discord.Option(str, description="The message to send to Songbird"),  # type: ignore[assignment]
        attachment: discord.Attachment | None = discord.Option(  # type: ignore[assignment]
            discord.Attachment,
            description="A text file or image to include",
            required=False,
            default=None,
        ),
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

            result = await self.services.chat.reply(
                context=context,
                message=message,
                uploads=[attachment] if attachment is not None else [],
            )

            if result.text:
                view = (
                    MemoryButtonView(result.memory_id, ctx.author.id, self.services.memory)
                    if result.memory_id is not None
                    else None
                )
                await send_messages(
                    ctx.followup,
                    result.text,
                    files=create_attachment_files(result.attachments),
                    view=view,
                    ephemeral=ephemeral,
                    max_chunks=self.followup_limit(ctx, reserve=0 if user_settings.chat_hint_seen else 1),
                )
                self.logger.info("Chat success", user_id=ctx.author.id, username=ctx.author.name)
                await self._maybe_send_chat_hint(ctx, user_settings.chat_hint_seen)
            else:
                await ctx.delete()

        except Exception as e:
            self.logger.exception("Chat failed", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Chat failed.")

    async def _load_attachment(self, attachment: discord.Attachment | None) -> AttachmentBatch:
        if attachment is None:
            return AttachmentBatch()
        return await self.services.attachments.load([attachment])

    async def _resolve_sources(self, sources: list[LLMSource]) -> list[LLMSource]:
        async def resolve(source: LLMSource) -> LLMSource:
            if not _is_grounding_redirect(source.url):
                return source
            resolved = await self.services.link_fixer.resolve_redirect(source.url)
            return source.model_copy(update={"url": resolved})

        return list(await asyncio.gather(*(resolve(source) for source in sources)))

    async def _maybe_send_chat_hint(
        self,
        ctx: discord.ApplicationContext,
        hint_seen: bool,
    ) -> None:
        if hint_seen:
            return

        try:
            if ctx.is_user_authorised():
                change = "You can change that in `/user-settings` → AI."
            else:
                change = "Add Songbird to your account (Add App in `/help`) to change that in `/user-settings` → AI."
            await ctx.followup.send(
                f"Heads up: `/chat` replies are private by default in servers. {change}",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            await self.services.user_settings.update(ctx.author.id, UpdateUserSettings(chat_hint_seen=True))
        except Exception as e:
            self.logger.exception("Chat hint failed", user_id=ctx.author.id, username=ctx.author.name, error=e)


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(LLMCog(bot))
