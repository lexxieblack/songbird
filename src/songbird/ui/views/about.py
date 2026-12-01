from typing import Any

from discord.ui import DesignerView, Section, Separator, TextDisplay, Thumbnail

from songbird import __version__
from songbird.bot import SongbirdBot
from songbird.ui.custom_components import BotLinkRow, SupportRow, generate_container
from songbird.utils.constants import SColor


class AboutView(DesignerView):
    def __init__(self, bot: SongbirdBot) -> None:
        super().__init__()
        if not bot.user:
            return

        owner_id = bot.settings.bot.owner_id
        owner_mention = f"<@{owner_id}> · " if owner_id else ""
        love_message = f"-# *Made with :hearts: by {owner_mention}v{__version__}*"

        components: list[Any] = [
            Section(
                TextDisplay(bot.settings.bot.short_description),
                accessory=Thumbnail(url=bot.user.display_avatar.url),
            ),
            TextDisplay(
                "**One install, two ways.** Add me to your account and I travel with you; add me to a server and we can share the room. "
                "Your conversations stay yours either way."
            ),
            TextDisplay(love_message),
            Separator(),
            BotLinkRow(bot),
        ]
        if bot.settings.bot.support_links:
            components.append(SupportRow(bot.settings.bot.support_links))

        self.add_item(
            generate_container(
                title=f"## About {bot.user.name}",
                components=components,
                color=SColor.SONGBIRD,
            )
        )
