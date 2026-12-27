"""The Hangman board: a 26-letter keyboard on the ephemeral hub message."""

from typing import TYPE_CHECKING, Any, cast

import structlog
from discord import ButtonStyle, Client, Interaction
from discord.ui import ActionRow, BaseView, Button, DesignerView, TextDisplay

from songbird.db.models.games.game import GameSnapshot, GameStatus
from songbird.games.base import GameError, StaleMove
from songbird.games.hangman import ALPHABET, HangmanEngine, HangmanState
from songbird.ui.custom_components import generate_container
from songbird.ui.games.boards import refresh_boards, result_text
from songbird.ui.games.solo import start_solo

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)

_KEYS_PER_ROW = 5


class _LetterButton(Button[Any]):
    def __init__(self, game_id: str, letter: str, *, style: ButtonStyle, disabled: bool) -> None:
        super().__init__(
            label=letter.upper(),
            style=style,
            custom_id=f"game:{game_id}:guess:{letter}",
            disabled=disabled,
        )
        self.action = f"guess:{letter}"

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, HangmanView):
            await view.act(interaction, self.action)


class _AgainButton(Button[Any]):
    def __init__(self, game_id: str) -> None:
        super().__init__(
            label="New game",
            style=ButtonStyle.success,
            custom_id=f"game:{game_id}:again",
        )

    async def callback(self, interaction: Interaction) -> None:
        view = self.view
        if isinstance(view, HangmanView):
            await view.play_again(interaction)


class HangmanView(DesignerView):
    """Persistent: every click resolves the game from its custom_id and the DB."""

    def __init__(self, snapshot: GameSnapshot, services: "ServiceContainer") -> None:
        super().__init__(timeout=None)
        self.snapshot = snapshot
        self.services = services
        self.game_id = snapshot.game.game_id
        self.meta = services.game.meta(snapshot.game.kind)

        engine = cast(HangmanEngine, services.game.engine(snapshot.game.kind))
        state = services.game.state(snapshot.game)
        active = snapshot.game.status is GameStatus.ACTIVE

        if isinstance(state, HangmanState):
            text = engine.public_text(state)
            legal = set(engine.legal_actions(state, 0)) if active else set()
            guessed = set(state.guessed)
            word = state.word
        else:
            text = "The board could not be loaded."
            legal = set()
            guessed = set()
            word = ""

        components: list[Any] = [TextDisplay(text)]
        outcome = result_text(snapshot)
        if outcome is not None:
            components.append(TextDisplay(outcome))
        for start in range(0, len(ALPHABET), _KEYS_PER_ROW):
            components.append(
                ActionRow(
                    *[
                        _LetterButton(
                            str(self.game_id),
                            letter,
                            style=(
                                ButtonStyle.success
                                if letter in guessed and letter in word
                                else ButtonStyle.secondary
                                if letter in guessed
                                else ButtonStyle.primary
                            ),
                            disabled=not active or f"guess:{letter}" not in legal,
                        )
                        for letter in ALPHABET[start : start + _KEYS_PER_ROW]
                    ]
                )
            )

        if snapshot.game.status is GameStatus.FINISHED:
            components.append(ActionRow(_AgainButton(str(self.game_id))))

        self.add_item(
            generate_container(
                title=f"## {self.meta.emoji} {self.meta.name}",
                subtitle="-# Guess the word, one letter at a time." if active else "-# Game over.",
                components=components,
                delete_button=False,
            )
        )

    async def act(self, interaction: Interaction, action: str) -> None:
        user = interaction.user
        if user is None:
            return
        await interaction.response.defer()

        try:
            snapshot = await self.services.game.play(self.game_id, user.id, action)
        except StaleMove as error:
            await interaction.followup.send(str(error), ephemeral=True)
            current = await self.services.game.get(self.game_id)
            if current is not None:
                await refresh_boards(
                    interaction,
                    current,
                    lambda _seat: HangmanView(current, self.services),
                )
            return
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to apply a Hangman action",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That guess could not be applied.", ephemeral=True)
            return

        await refresh_boards(
            interaction,
            snapshot,
            lambda _seat: HangmanView(snapshot, self.services),
        )

    async def play_again(self, interaction: Interaction) -> None:
        user = interaction.user
        if user is None:
            return
        if not any(player.user_id == user.id for player in self.snapshot.players):
            await interaction.response.send_message("That game is not yours.", ephemeral=True)
            return
        await interaction.response.defer()

        channel_id = self.snapshot.game.channel_id
        message = interaction.message
        if channel_id is None or message is None:
            await interaction.followup.send("That board could not be reset.", ephemeral=True)
            return

        try:
            snapshot = await start_solo(
                self.services,
                kind=self.snapshot.game.kind,
                user_id=user.id,
                guild_id=self.snapshot.game.guild_id,
                channel_id=channel_id,
                message_id=message.id,
            )
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            logger.exception(
                "Failed to start another Hangman game",
                user_id=user.id,
                username=user.name,
                game_id=str(self.game_id),
            )
            await interaction.followup.send("That game could not be restarted.", ephemeral=True)
            return

        await interaction.edit_original_response(view=HangmanView(snapshot, self.services))


def build_view(
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    seat: int | None = None,
    client: Client | None = None,
) -> BaseView:
    del seat, client
    return HangmanView(snapshot, services)
