from urllib.parse import urlparse

from discord import ButtonStyle
from discord.ui import Button, View

from songbird.models.llm import LLMSource


class SourceLinksView(View):
    """A stateless row of link buttons for search and URL-context sources."""

    def __init__(self, sources: list[LLMSource]) -> None:
        super().__init__(timeout=None)
        for source in sources:
            if len(self.children) == 5:
                break
            if not source.url.startswith(("http://", "https://")):
                continue
            host = urlparse(source.url).hostname or ""
            label = (source.title or host or source.url)[:80]
            self.add_item(Button(label=label, url=source.url, style=ButtonStyle.url))
