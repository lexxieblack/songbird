"""Renderer registry. Kept in ui/ so the engine package stays Discord-free."""

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Protocol

import discord

from songbird.db.models.games.game import GameSnapshot
from songbird.games.base import UnknownGame
from songbird.ui.games.battleship import build_view as build_battleship_view
from songbird.ui.games.blackjack import build_view as build_blackjack_view
from songbird.ui.games.connect4 import build_view as build_connect4_view
from songbird.ui.games.deathroll import build_view as build_deathroll_view
from songbird.ui.games.hangman import build_view as build_hangman_view
from songbird.ui.games.portau import build_view as build_portau_view
from songbird.ui.games.tictactoe import build_view as build_tictactoe_view

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer


class Renderer(Protocol):
    def __call__(
        self,
        snapshot: GameSnapshot,
        services: "ServiceContainer",
        *,
        seat: int | None = None,
        client: discord.Client | None = None,
    ) -> discord.ui.BaseView: ...


RENDERERS: dict[str, Renderer] = {
    "battleship": build_battleship_view,
    "blackjack": build_blackjack_view,
    "connect4": build_connect4_view,
    "deathroll": build_deathroll_view,
    "deathroll_free": build_deathroll_view,
    "hangman": build_hangman_view,
    "portau": build_portau_view,
    "portau_solo": build_portau_view,
    "tictactoe": build_tictactoe_view,
    "tictactoe_solo": build_tictactoe_view,
}


def validate_renderers(kinds: Iterable[str], renderers: Mapping[str, Renderer]) -> None:
    missing = sorted(set(kinds) - set(renderers))
    if missing:
        raise ValueError(f"games without a renderer: {', '.join(missing)}")
    unknown = sorted(set(renderers) - set(kinds))
    if unknown:
        raise ValueError(f"renderers for unknown games: {', '.join(unknown)}")


def render(
    snapshot: GameSnapshot,
    services: "ServiceContainer",
    *,
    seat: int | None = None,
    client: discord.Client | None = None,
) -> discord.ui.BaseView:
    renderer = RENDERERS.get(snapshot.game.kind)
    if renderer is None:
        raise UnknownGame(f"No renderer for {snapshot.game.kind}")
    return renderer(snapshot, services, seat=seat, client=client)
