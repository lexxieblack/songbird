from io import BytesIO

from discord import File
from discord.ui import DesignerView, TextDisplay

from songbird.models.image_translation import ImageTranslationResult
from songbird.ui.custom_components import generate_container
from songbird.utils.text import truncate_text


def image_translation_reply(result: ImageTranslationResult) -> tuple[str, File]:
    """Caption and attachment shared by the slash command and the message modal."""
    suffix = "jpg" if result.image.startswith(b"\xff\xd8") else "png"
    return f"**{result.source_name} > {result.target_name}**", File(fp=BytesIO(result.image), filename=f"translated.{suffix}")


class TranslateView(DesignerView):
    def __init__(self, source_name: str, target_name: str, translated_text: str) -> None:
        super().__init__(timeout=180)
        self.add_item(
            generate_container(
                title=f"## {source_name} > {target_name}",
                # TextDisplay stops at 4000 characters.
                components=[TextDisplay(truncate_text(translated_text, 4000))],
            )
        )
