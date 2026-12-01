import re
from types import SimpleNamespace
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import discord
from discord.commands import AutocompleteContext
from discord.ext import commands

from songbird.cogs.base import BaseCog
from songbird.commands.tools.currency import CurrencyHandler
from songbird.commands.tools.translate import TranslateHandler
from songbird.commands.tools.wolfram import WolframHandler
from songbird.models.currency import CurrencyError
from songbird.ui.modals.file import FileModal
from songbird.ui.modals.translate import TranslateMessageModal, TranslateModal
from songbird.ui.views.translate import TranslateView
from songbird.utils.text import link as format_link
from songbird.utils.urls import domain_of

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot

_URL_ONLY = re.compile(r"https?://\S+")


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

        self.logger.debug("Tool handlers initialized")

    @discord.slash_command(
        name="translate",
        description="Translate text between languages using Google Cloud Translation",
    )
    async def translate(
        self,
        ctx: discord.ApplicationContext,
        text: str | None = discord.Option(str, description="The text to translate", required=False, default=None),  # type: ignore[assignment]
        to_lang: str = discord.Option(str, description="Target language to translate to", required=False, default="english"),  # type: ignore[assignment]
        from_lang: str = discord.Option(
            str, description="Source language (auto-detect if not specified)", required=False, default="auto"
        ),  # type: ignore[assignment]
    ) -> None:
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

        except Exception as e:
            self.logger.exception("translate_error", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Translation failed.")

    def _check_image_cooldown(self, author: discord.Member | discord.User) -> None:
        # CooldownMapping is typed for Message, but BucketType.user only reads `.author`.
        bucket = self._image_cooldown.get_bucket(SimpleNamespace(author=author))  # type: ignore[arg-type]
        retry_after = bucket.update_rate_limit()
        if retry_after:
            raise commands.CommandOnCooldown(bucket, retry_after, commands.BucketType.user)

    @discord.message_command(
        name="Translate",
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
            self._check_image_cooldown(ctx.author)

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
    )
    async def file(self, ctx: discord.ApplicationContext) -> None:
        modal = FileModal()
        await ctx.send_modal(modal)

    @discord.slash_command(
        name="wolfram",
        description="Query Wolfram Alpha for computational knowledge",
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
        await ctx.followup.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())

    @discord.slash_command(
        name="fix",
        description="Fix social media links for better embeds",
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

            for fixed_link in fixed_links:
                domain = domain_of(fixed_link)
                await ctx.followup.send(format_link(domain, fixed_link), allowed_mentions=discord.AllowedMentions.none())

            self.logger.info("Fix success", user_id=ctx.author.id, username=ctx.author.name)

        except Exception as e:
            self.logger.exception("Fix error", user_id=ctx.author.id, username=ctx.author.name, error=e)
            await self.send_error(ctx, "Link fixing failed.")

    @discord.slash_command(
        name="ping",
        description="Ping the bot",
    )
    async def ping(self, ctx: discord.ApplicationContext) -> None:
        latency = round(self.bot.latency * 1000)
        await ctx.respond(f":satellite: `{latency}`ms")


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(ToolsCog(bot))
