"""The ephemeral daily transmission board and its persistent Play button."""

from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any

import discord
import structlog
from discord import ButtonStyle, Interaction
from discord.ui import ActionRow, Button, Container, DesignerView, TextDisplay, View

from songbird.db.models.games.daily import DailyLeaderboardRow, DailyStatus
from songbird.games.base import GameError
from songbird.games.daily import DAILY_KIND
from songbird.ui.custom_components import CallbackButton, DeleteButton, generate_container
from songbird.ui.games.help import HelpView, entries
from songbird.utils.constants import SColor

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)

_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_EMPTY_ROW = "⬜⬜⬜⬜⬜"


def _board_text(status: DailyStatus, draft: str) -> str:
    lines = [f"{''.join(letter.emoji for letter in row.results)} **{row.guess}**" for row in status.rows]

    if not status.finished:
        typed = draft.ljust(5, "·")
        lines.append(f"{_EMPTY_ROW} **{typed}**")

    shown = len(status.rows) + (0 if status.finished else 1)
    lines.extend([_EMPTY_ROW] * max(0, status.max_guesses - shown))

    if status.finished:
        if status.solved:
            result = f"**Solved in {len(status.rows)}/{status.max_guesses}.** Streak: **{status.streak}**."
        else:
            answer = (status.answer or "").upper()
            result = f"**The word was {answer}.** Streak reset."
        if status.bonus:
            result += f" Bonus: **+{status.bonus:,} eddies**."
    else:
        result = f"-# Guess {len(status.rows) + 1}/{status.max_guesses} · Streak: **{status.streak}**"

    return f"### Daily transmission · {status.day.isoformat()}\n" + "\n".join(lines) + f"\n\n{result}"


class _KeyButton(Button[Any]):
    def __init__(self, user_id: int, day: str, label: str, action: str, *, disabled: bool = False) -> None:
        super().__init__(
            label=label,
            style=ButtonStyle.secondary,
            custom_id=f"daily:{user_id}:{day}:{action}",
            disabled=disabled,
        )
        self.action = action

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, TransmissionView):
            await view.press(interaction, self.action)


class TransmissionView(DesignerView):
    def __init__(
        self,
        status: DailyStatus,
        services: "ServiceContainer",
        user_id: int,
        *,
        draft: str | None = None,
    ) -> None:
        super().__init__(timeout=900)
        self.status = status
        self.services = services
        self.user_id = user_id

        typed = draft if draft is not None else services.daily.draft(user_id, status.day)
        container: Container[Any] = Container(color=SColor.SONGBIRD)
        container.add_item(TextDisplay(_board_text(status, typed)))

        rows = [list(_ALPHABET[index : index + 5]) for index in range(0, len(_ALPHABET), 5)]
        rows[-1].extend(["enter", "backspace"])
        for index, row in enumerate(rows):
            keys: list[Button[Any]] = [
                _KeyButton(
                    self.user_id,
                    status.day.isoformat(),
                    "Enter" if key == "enter" else "⌫" if key == "backspace" else key,
                    key,
                    disabled=status.finished,
                )
                for key in row
            ]
            if index == len(rows) - 1:
                keys.append(DeleteButton(user_id))
            container.add_item(ActionRow(*keys))

        self.add_item(container)

    async def press(self, interaction: Interaction, action: str) -> None:
        if self.status.finished:
            return

        if action == "enter":
            await interaction.response.defer()
            draft = self.services.daily.draft(self.user_id, self.status.day)
            try:
                status = await self.services.daily.guess(self.user_id, draft)
            except GameError as error:
                await interaction.followup.send(str(error), ephemeral=True)
                return
            await interaction.edit_original_response(view=TransmissionView(status, self.services, self.user_id))
            return

        if action == "backspace":
            typed = self.services.daily.backspace(self.user_id, self.status.day)
        else:
            typed = self.services.daily.type_letter(self.user_id, self.status.day, action)

        await interaction.response.edit_message(view=TransmissionView(self.status, self.services, self.user_id, draft=typed))


class _PlayButton(Button[Any]):
    def __init__(self, services: "ServiceContainer") -> None:
        super().__init__(
            label="Play",
            style=ButtonStyle.success,
            custom_id="daily:play",
        )
        self.services = services

    async def callback(self, interaction: Interaction) -> None:
        user = interaction.user
        if user is None:
            return
        await interaction.response.defer(ephemeral=True)
        try:
            status = await self.services.daily.start(user.id)
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception("Failed to start the daily transmission", user_id=user.id, username=user.name)
            await interaction.followup.send(
                "The daily transmission could not be loaded. Try again later.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            view=TransmissionView(status, self.services, user.id),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class _HelpButton(Button[Any]):
    """Persistent rules button for the public daily post."""

    def __init__(self, services: "ServiceContainer") -> None:
        super().__init__(
            label="How to play",
            style=ButtonStyle.secondary,
            custom_id="daily:how",
        )
        self.services = services

    async def callback(self, interaction: Interaction) -> None:
        await interaction.response.send_message(
            view=HelpView(entries(self.services.game.enabled_metas()), DAILY_KIND),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class DailyPlayView(View):
    """Persistent view for the daily post; two global custom_ids."""

    def __init__(self, services: "ServiceContainer") -> None:
        super().__init__(timeout=None)
        self.add_item(_PlayButton(services))
        self.add_item(_HelpButton(services))


class DailyLeaderboardView(DesignerView):
    def __init__(
        self,
        rows: Sequence[DailyLeaderboardRow],
        names: dict[int, str],
        *,
        offset: int,
        has_next: bool,
        on_page: Callable[[Interaction, int], Awaitable[None]],
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=300)

        if rows:
            lines = [
                f"`{index:>2}.` **{names.get(row.user_id, f'User {row.user_id}')}** · "
                f"{row.current_streak} streak · {row.total_solved} solved"
                for index, row in enumerate(rows, start=offset + 1)
            ]
            body = "\n".join(lines)
        else:
            body = "-# No completed transmissions yet."

        components: list[Any] = [TextDisplay(body)]
        buttons: list[CallbackButton] = []
        if offset > 0:
            buttons.append(
                CallbackButton(
                    "Previous",
                    lambda interaction: on_page(interaction, max(0, offset - 10)),
                    author_id=author_id,
                )
            )
        if has_next:
            buttons.append(
                CallbackButton(
                    "Next",
                    lambda interaction: on_page(interaction, offset + 10),
                    author_id=author_id,
                )
            )
        if buttons:
            components.append(ActionRow(*buttons))

        self.add_item(
            generate_container(
                title="## 📡 Daily transmission",
                subtitle=f"-# Current streak · page {offset // 10 + 1}",
                components=components,
                delete_author_id=author_id,
            )
        )
