from typing import TYPE_CHECKING, Any

from discord import MediaGalleryItem, SeparatorSpacingSize
from discord.ui import DesignerView, MediaGallery, Separator, TextDisplay

from songbird.ui.custom_components import SupportRow, generate_container
from songbird.utils.constants import SColor

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot


class SupportView(DesignerView):
    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__()
        settings = bot.settings.bot
        components: list[Any] = []

        if settings.support_banner_url:
            components += [
                MediaGallery(MediaGalleryItem(url=settings.support_banner_url)),  # type: ignore[no-untyped-call]
                Separator(divider=False, spacing=SeparatorSpacingSize.small),
            ]

        components.append(
            TextDisplay(
                "**Songbird is free to use.** Tips cover the Gemini API, the database, and hosting — "
                "nothing is locked behind a payment."
            )
        )
        if settings.support_links:
            components.append(SupportRow(settings.support_links))
        else:
            components.append(TextDisplay("-# No donation links are configured right now."))

        self.add_item(
            generate_container(
                title="## Support Songbird",
                components=components,
                color=SColor.KOFI,
            )
        )
