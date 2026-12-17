import re
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import discord
from discord.commands import AutocompleteContext
from discord.ext import commands

from songbird.cogs.base import BOTH_APPS, BaseCog
from songbird.commands.tools.currency import CurrencyHandler
from songbird.commands.tools.translate import TranslateHandler
from songbird.commands.tools.wolfram import WolframHandler
from songbird.listeners.common import send_messages
from songbird.models.currency import CurrencyError
from songbird.models.exception import GifError, SearchError
from songbird.models.image_translation import ImageTranslationError
from songbird.models.llm import LLMSource
from songbird.models.translation import TranslationError
from songbird.services.search import normalise_site
from songbird.ui.modals.file import FileModal
from songbird.ui.modals.translate import TranslateMessageModal, TranslateModal
from songbird.ui.views.sources import SourceLinksView
from songbird.ui.views.translate import TranslateView, image_translation_reply
from songbird.utils.cooldown import check_cooldown
from songbird.utils.text import link as format_link
from songbird.utils.urls import domain_of

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot

_URL_ONLY = re.compile(r"https?://\S+")
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".avif", ".gif"}
_VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}


def _is_image(attachment: discord.Attachment) -> bool:
    return (attachment.content_type or "").startswith("image/") or Path(attachment.filename or "").suffix.lower() in _IMAGE_SUFFIXES


def _is_video(attachment: discord.Attachment) -> bool:
    return (attachment.content_type or "").startswith("video/") or Path(attachment.filename or "").suffix.lower() in _VIDEO_SUFFIXES


class ToolsCog(BaseCog):
    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__(bot)

        self.translate_handler = TranslateHandler(self.services.translation, self.services.image_translation)
        self.wolfram_handler = WolframHandler(self.services.wolfram)
        self.currency_handler = CurrencyHandler(self.services.currency)

        # Decorator cooldowns are fixed at import time, so image translation enforces its own window.
        self._image_cooldown: commands.CooldownMapping = commands.CooldownMapping.from_cooldown(
            1, self.settings.translation.image_cooldown_seconds, commands.BucketType.user
        )
        self._gif_cooldown: commands.CooldownMapping = commands.CooldownMapping.from_cooldown(
            1, self.settings.gif.cooldown_seconds, commands.BucketType.user
        )
        self._search_cooldown: commands.CooldownMapping = commands.CooldownMapping.from_cooldown(
            1, self.settings.search.cooldown_seconds, commands.BucketType.user
        )

        self.logger.debug("Tool handlers initialized")

    @discord.slash_command(
        name="translate",
        description="Translate text or an uploaded image using Google Cloud Translation",
        **BOTH_APPS,
    )
    async def translate(
        self,
        ctx: discord.ApplicationContext,
        text: str | None = discord.Option(str, description="The text to translate", required=False, default=None),  # type: ignore[assignment]
        image: discord.Attachment | None = discord.Option(  # type: ignore[assignment]
            discord.Attachment, description="Or upload an image to translate", required=False, default=None
        ),
        to_lang: str = discord.Option(str, description="Target language to translate to", required=False, default="english"),  # type: ignore[assignment]
        from_lang: str = discord.Option(
            str, description="Source language (auto-detect if not specified)", required=False, default="auto"
        ),  # type: ignore[assignment]
    ) -> None:
        if text and image is not None:
            await self.send_error(ctx, "Give me either text or an uploaded image, not both.")
            return
        if image is not None:
            await self._translate_attachment(ctx, image, to_lang, from_lang)
            return
        if not text:
            modal = TranslateModal(self.translate_handler.translate_with_meta)
            await ctx.interaction.response.send_modal(modal)
            return

        await ctx.defer()

        self.logger.info(
            "Translate command",
            user_id=ctx.author.id,
            username=ctx.author.name,
            to_lang=to_lang,
            from_lang=from_lang,
            text_length=len(text),
        )

        try:
            source_name, target_name, translated_text = await self.translate_handler.translate_with_meta(
                text=text,
                target_lang=to_lang,
                source_lang=from_lang,
            )

            view = TranslateView(source_name, target_name, translated_text)
            await ctx.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none())

            self.logger.info(
                "Translate success",
                user_id=ctx.author.id,
                username=ctx.author.name,
                source_lang=from_lang,
                target_lang=to_lang,
            )

        except TranslationError as e:
            self.logger.exception("translate_error", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, str(e))
        except Exception as e:
            self.logger.exception("translate_error", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Translation failed.")

    async def _translate_attachment(
        self,
        ctx: discord.ApplicationContext,
        image: discord.Attachment,
        to_lang: str,
        from_lang: str,
    ) -> None:
        if not _is_image(image):
            await self.send_error(ctx, "That attachment isn't an image.")
            return
        await check_cooldown(self._image_cooldown, ctx.author, self.bot)
        await ctx.defer()
        self.logger.info(
            "Translate image command",
            user_id=ctx.author.id,
            username=ctx.author.name,
            to_lang=to_lang,
            from_lang=from_lang,
            attachment_bytes=image.size,
        )
        try:
            data = await image.read()
            result = await self.translate_handler.translate_image_with_meta(data, to_lang, from_lang)
        except ImageTranslationError as e:
            self.logger.info(
                "Image translation rejected",
                user_id=ctx.author.id,
                username=ctx.author.name,
                reason=str(e),
            )
            await self.send_error(ctx, str(e))
            return
        except discord.HTTPException as e:
            self.logger.warning(
                "Image attachment download failed",
                user_id=ctx.author.id,
                username=ctx.author.name,
                error=e,
            )
            await self.send_error(ctx, "I could not download that image.")
            return
        except Exception as e:
            self.logger.exception(
                "Image translation failed",
                user_id=ctx.author.id,
                username=ctx.author.name,
                error=e,
            )
            await self.send_error(ctx, "Translation failed.")
            return

        caption, file = image_translation_reply(result)
        await ctx.followup.send(content=caption, file=file, allowed_mentions=discord.AllowedMentions.none())
        self.logger.info(
            "Translate image success",
            user_id=ctx.author.id,
            username=ctx.author.name,
            source_lang=result.source_name,
            target_lang=result.target_name,
        )

    @discord.message_command(
        name="Translate",
        **BOTH_APPS,
    )
    async def translate_message(
        self,
        ctx: discord.ApplicationContext,
        message: discord.Message,
    ) -> None:
        attachment = next(
            (item for item in message.attachments if (item.content_type or "").startswith("image/")),
            None,
        )
        image_url = None if attachment is not None else self._linked_image_url(message)
        if attachment is not None or image_url is not None:
            await check_cooldown(self._image_cooldown, ctx.author, self.bot)

        modal = TranslateMessageModal(
            message,
            self.translate_handler.translate_with_meta,
            self.translate_handler.translate_image_with_meta,
            self.translate_handler.translate_image_url_with_meta,
            attachment,
            image_url,
        )
        await ctx.send_modal(modal)

    @staticmethod
    def _linked_image_url(message: discord.Message) -> str | None:
        """Use Discord's proxied embed image when the message is just an image link, never the raw host."""
        content = message.content.strip()
        if content and not _URL_ONLY.fullmatch(content):
            return None
        for embed in message.embeds:
            for media in (embed.image, embed.thumbnail):
                if media is not None and media.proxy_url:
                    return media.proxy_url
        return None

    @discord.slash_command(
        name="file",
        description="Sends a text file with the given content",
        **BOTH_APPS,
    )
    async def file(self, ctx: discord.ApplicationContext) -> None:
        modal = FileModal()
        await ctx.send_modal(modal)

    @discord.slash_command(
        name="wolfram",
        description="Query Wolfram Alpha for computational knowledge",
        **BOTH_APPS,
    )
    async def wolfram(
        self,
        ctx: discord.ApplicationContext,
        query: str = discord.Option(str, description="The query to send to Wolfram Alpha"),  # type: ignore[assignment]
    ) -> None:
        if not query:
            await self.send_error(ctx, "Please provide a query for Wolfram Alpha.")
            return

        await ctx.defer()

        self.logger.info("Wolfram command", user_id=ctx.author.id, username=ctx.author.name, query=query)

        try:
            reply_gif = await self.wolfram_handler.query(query)
            if reply_gif:
                embed = discord.Embed().set_image(url=f"attachment://{reply_gif.filename}")
                await ctx.followup.send(file=reply_gif, embed=embed, allowed_mentions=discord.AllowedMentions.none())
                self.logger.info("Wolfram query completed", user_id=ctx.author.id, username=ctx.author.name, query=query)
            else:
                await self.send_error(ctx, "Wolfram query failed.")

        except Exception as e:
            self.logger.exception("Wolfram query failed", user_id=ctx.author.id, username=ctx.author.name, query=query, error=e)
            await self.send_error(ctx, "Wolfram query failed.")

    async def currency_autocomplete(self, ctx: AutocompleteContext) -> list[discord.OptionChoice]:
        try:
            return await self.currency_handler.autocomplete(ctx.value or "")
        except Exception as e:
            self.logger.debug("Currency autocomplete failed", error=e)
            return []

    @discord.slash_command(
        name="convert",
        description="Convert between currencies using current exchange rates",
        **BOTH_APPS,
    )
    async def convert(
        self,
        ctx: discord.ApplicationContext,
        amount: float = discord.Option(float, description="The amount to convert", min_value=0),  # type: ignore[assignment]
        from_: str = discord.Option(  # type: ignore[assignment]
            str,
            name="from",
            description="The source currency",
            autocomplete=currency_autocomplete,
        ),
        to_: str = discord.Option(  # type: ignore[assignment]
            str,
            name="to",
            description="The target currency",
            autocomplete=currency_autocomplete,
        ),
    ) -> None:
        await ctx.defer()

        self.logger.info("Convert command", user_id=ctx.author.id, username=ctx.author.name, amount=amount, base=from_, to=to_)

        try:
            result = await self.currency_handler.convert(amount, from_, to_)
        except CurrencyError as e:
            self.logger.exception("Currency conversion rejected", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, str(e))
            return
        except Exception as e:
            self.logger.exception("Currency conversion failed", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Currency conversion failed.")
            return

        embed = discord.Embed(
            title="Currency Conversion",
            description=self.currency_handler.format_result(result),
            colour=discord.Colour.green(),
        )
        try:
            await ctx.followup.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            self.logger.exception("Failed to send conversion", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "I couldn't send the conversion. Please try again.")

    @discord.slash_command(
        name="fix",
        description="Fix social media links for better embeds",
        **BOTH_APPS,
    )
    async def fix(
        self,
        ctx: discord.ApplicationContext,
        link: str = discord.Option(str, description="The link to fix and sanitize"),  # type: ignore[assignment]
    ) -> None:
        if not link:
            await self.send_error(ctx, "Please provide a link to fix.")
            return

        parsed = urlparse(link)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            await self.send_error(ctx, "Please provide a valid http(s) link.")
            return

        await ctx.defer()

        self.logger.info("Fix command", user_id=ctx.author.id, username=ctx.author.name, text_length=len(link))

        try:
            fixed_links = await self.services.link_fixer.fix(link)
            if not fixed_links:
                await self.send_error(ctx, "Link fixing failed.")
                return

            reply = "\n".join(format_link(domain_of(fixed_link), fixed_link) for fixed_link in fixed_links)
            await send_messages(ctx.followup, reply, max_chunks=self.followup_limit(ctx))

            self.logger.info("Fix success", user_id=ctx.author.id, username=ctx.author.name)

        except Exception as e:
            self.logger.exception("Fix error", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Link fixing failed.")

    @discord.slash_command(
        name="search",
        description="Find web pages about a topic",
        **BOTH_APPS,
    )
    async def search(
        self,
        ctx: discord.ApplicationContext,
        query: str = discord.Option(str, description="What to search for"),  # type: ignore[assignment]
        site: str | None = discord.Option(  # type: ignore[assignment]
            str, description="Only return results from this domain", required=False, default=None
        ),
    ) -> None:
        if not query.strip():
            await self.send_error(ctx, "Please provide something to search for.")
            return

        await check_cooldown(self._search_cooldown, ctx.author, self.bot)
        await ctx.defer()

        self.logger.info("Search command", user_id=ctx.author.id, username=ctx.author.name, query=query, site=site)

        try:
            results = await self.services.search.search(query, site=site)
        except SearchError as e:
            self.logger.exception("Search unavailable", user_id=ctx.author.id, username=ctx.author.name, query=query, error=e)
            await self.send_error(ctx, "Search is unavailable right now.")
            return
        except Exception as e:
            self.logger.exception("Search failed", user_id=ctx.author.id, username=ctx.author.name, query=query, error=e)
            await self.send_error(ctx, "Search failed.")
            return

        if not results:
            domain = normalise_site(site)
            await self.send_error(ctx, f"No results on {domain}." if domain else "No results for that query.")
            return

        top, rest = results[0], results[1:]
        lines = [f"**{top.title}**"]
        if top.description:
            lines.append(top.description)
        # Angle brackets keep the link clickable without a full page preview in the channel.
        lines.append(f"<{top.url}>")
        view = SourceLinksView([LLMSource(url=result.url, title=result.title) for result in rest]) if rest else None

        await send_messages(ctx.followup, "\n".join(lines), view=view, max_chunks=self.followup_limit(ctx))
        self.logger.info("Search success", user_id=ctx.author.id, username=ctx.author.name, results=len(results))

    @discord.slash_command(
        name="gif",
        description="Turn a short video or still image into a GIF",
        **BOTH_APPS,
    )
    async def gif(
        self,
        ctx: discord.ApplicationContext,
        link: str | None = discord.Option(  # type: ignore[assignment]
            str, description="Video link (X, Bluesky, TikTok, Instagram, YouTube, or Reddit)", required=False, default=None
        ),
        video: discord.Attachment | None = discord.Option(  # type: ignore[assignment]
            discord.Attachment, description="Or upload a video or image", required=False, default=None
        ),
        start: int = discord.Option(  # type: ignore[assignment]
            int, description="Seconds into the video to start", required=False, default=0, min_value=0
        ),
        duration: int | None = discord.Option(  # type: ignore[assignment]
            int, description="GIF length in seconds", required=False, default=None, min_value=1
        ),
    ) -> None:
        link = (link or "").strip()
        if bool(link) == (video is not None):
            await self.send_error(ctx, "Give me either a link or an uploaded file, not both.")
            return

        duration = duration or self.settings.gif.default_duration_seconds
        is_image = video is not None and _is_image(video)
        if not is_image and duration > self.settings.gif.max_duration_seconds:
            await self.send_error(ctx, f"A GIF can be at most {self.settings.gif.max_duration_seconds} seconds.")
            return

        if video is not None:
            if not is_image and not _is_video(video):
                await self.send_error(ctx, "That attachment isn't a video or an image.")
                return
            if video.size > self.settings.gif.max_source_bytes:
                await self.send_error(ctx, f"That {'image' if is_image else 'video'} is larger than the limit.")
                return

        await check_cooldown(self._gif_cooldown, ctx.author, self.bot)
        await ctx.defer()

        self.logger.info(
            "GIF command",
            user_id=ctx.author.id,
            username=ctx.author.name,
            has_link=bool(link),
            start=start,
            duration=duration,
        )

        max_bytes = min(
            ctx.guild.filesize_limit if ctx.guild else self.settings.gif.max_output_bytes,
            self.settings.gif.max_output_bytes,
        )

        try:
            if video is not None:
                data = await video.read()
                if is_image:
                    result = await self.services.gif.from_image(data, max_bytes)
                else:
                    result = await self.services.gif.from_bytes(data, start, duration, max_bytes)
            else:
                result = await self.services.gif.from_link(link, start, duration, max_bytes)
        except GifError as e:
            self.logger.info("GIF rejected", user_id=ctx.author.id, username=ctx.author.name, reason=str(e))
            await self.send_error(ctx, str(e))
            return
        except Exception as e:
            self.logger.exception("GIF conversion failed", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "GIF conversion failed.")
            return

        file = discord.File(fp=BytesIO(result), filename="songbird.gif")
        embed = discord.Embed().set_image(url="attachment://songbird.gif")
        try:
            await ctx.followup.send(file=file, embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            self.logger.exception("Failed to send GIF", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "I couldn't send the GIF. Please try again.")
            return

        self.logger.info(
            "GIF sent",
            user_id=ctx.author.id,
            username=ctx.author.name,
            start=start,
            duration=duration,
            bytes=len(result),
        )

    @discord.slash_command(
        name="ping",
        description="Ping the bot",
        **BOTH_APPS,
    )
    async def ping(self, ctx: discord.ApplicationContext) -> None:
        latency = round(self.bot.latency * 1000)
        await ctx.respond(f":satellite: `{latency}`ms")


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(ToolsCog(bot))
