"""The `/changelog` panel: pick a release and page through its notes."""

from collections.abc import Sequence
from typing import Any

from discord import ButtonStyle, Interaction, SelectOption
from discord.ui import ActionRow, Button, DesignerView, Select, TextDisplay

from songbird.changelog import ChangelogEntry, paginate_markdown
from songbird.ui.custom_components import MAX_SELECT_VALUES, generate_container
from songbird.utils.permissions import can_interact


class _VersionSelect(Select[Any]):
    def __init__(self, entries: Sequence[ChangelogEntry], selected: str, author_id: int | None) -> None:
        self._entries = tuple(entries)
        self._author_id = author_id
        super().__init__(
            placeholder="Select a version",
            min_values=1,
            max_values=1,
            options=[
                SelectOption(
                    label=f"v{entry.version}",
                    value=entry.version,
                    description=f"Released {entry.released.isoformat()}",
                    default=entry.version == selected,
                )
                for entry in entries
            ],
        )

    async def callback(self, interaction: Interaction) -> None:
        if not await can_interact(interaction, self._author_id):
            return
        values = self.values or []
        if values:
            await interaction.response.edit_message(
                view=ChangelogView(self._entries, selected=values[0], author_id=self._author_id)
            )


class _PageButton(Button[Any]):
    def __init__(
        self,
        label: str,
        entries: Sequence[ChangelogEntry],
        selected: str,
        target_page: int,
        *,
        disabled: bool,
        author_id: int | None,
    ) -> None:
        super().__init__(label=label, style=ButtonStyle.secondary, disabled=disabled)
        self._entries = tuple(entries)
        self._selected = selected
        self._target_page = target_page
        self._author_id = author_id

    async def callback(self, interaction: Interaction) -> None:
        if not await can_interact(interaction, self._author_id):
            return
        await interaction.response.edit_message(
            view=ChangelogView(
                self._entries,
                selected=self._selected,
                page=self._target_page,
                author_id=self._author_id,
            )
        )


class ChangelogView(DesignerView):
    def __init__(
        self,
        entries: Sequence[ChangelogEntry],
        *,
        selected: str | None = None,
        page: int = 0,
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=300)
        self.entries = tuple(entries)
        if not self.entries:
            raise ValueError("changelog requires at least one entry")

        visible = self.entries[:MAX_SELECT_VALUES]
        versions = {entry.version for entry in visible}
        chosen = selected if selected in versions else visible[0].version
        entry = next(entry for entry in visible if entry.version == chosen)
        pages = paginate_markdown(entry.body)
        current_page = max(0, min(page, len(pages) - 1))

        subtitle = f"-# v{entry.version} · Released {entry.released.isoformat()}"
        if len(pages) > 1:
            subtitle += f" · Page {current_page + 1} of {len(pages)}"

        components: list[Any] = [
            TextDisplay(pages[current_page]),
            ActionRow(_VersionSelect(visible, chosen, author_id)),
        ]
        if len(pages) > 1:
            components.append(
                ActionRow(
                    _PageButton(
                        "Previous",
                        self.entries,
                        chosen,
                        current_page - 1,
                        disabled=current_page == 0,
                        author_id=author_id,
                    ),
                    _PageButton(
                        "Next",
                        self.entries,
                        chosen,
                        current_page + 1,
                        disabled=current_page == len(pages) - 1,
                        author_id=author_id,
                    ),
                )
            )

        self.add_item(
            generate_container(
                title="## Changelog",
                subtitle=subtitle,
                components=components,
                delete_author_id=author_id,
            )
        )
