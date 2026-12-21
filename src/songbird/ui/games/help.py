"""The how-to-play panel: one page per game, behind a select."""

from collections.abc import Sequence
from typing import Any

from discord import ComponentType, Interaction, SelectOption
from discord.ui import ActionRow, DesignerView, Select, TextDisplay

from songbird.games.base import GameMeta
from songbird.games.daily import DAILY_EMOJI, DAILY_KIND, DAILY_NAME
from songbird.games.help import FOOTER, PAGES
from songbird.ui.custom_components import generate_container


def entries(metas: Sequence[GameMeta]) -> list[tuple[str, str]]:
    """Every playable game as (kind, label), with the daily first."""
    items = [(meta.kind, f"{meta.emoji} {meta.name}") for meta in metas]
    items.insert(0, (DAILY_KIND, f"{DAILY_EMOJI} {DAILY_NAME}"))
    return items


class _GameSelect(Select[Any]):
    def __init__(self, items: Sequence[tuple[str, str]], selected: str, author_id: int | None) -> None:
        super().__init__(
            select_type=ComponentType.string_select,
            placeholder="Choose a game",
            options=[SelectOption(label=label, value=kind, default=kind == selected) for kind, label in items],
        )
        self._items = list(items)
        self._author_id = author_id

    async def callback(self, interaction: Interaction) -> None:
        values = self.values or []
        if not values:
            await interaction.response.defer()
            return
        await interaction.response.edit_message(view=HelpView(self._items, values[0], author_id=self._author_id))


class HelpView(DesignerView):
    def __init__(
        self,
        items: Sequence[tuple[str, str]],
        selected: str | None = None,
        *,
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=300)
        self._items = list(items)
        kinds = {kind for kind, _ in self._items}
        # A disabled or unknown game falls back to the first entry.
        self.selected = selected if selected in kinds else self._items[0][0]
        label = next(label for kind, label in self._items if kind == self.selected)
        body = PAGES.get(self.selected, "-# Rules for this game are not available yet.")

        self.add_item(
            generate_container(
                title="## How to play",
                subtitle=f"-# {label}",
                components=[
                    TextDisplay(body),
                    ActionRow(_GameSelect(self._items, self.selected, author_id)),
                    TextDisplay(FOOTER),
                ],
                delete_author_id=author_id,
            )
        )
