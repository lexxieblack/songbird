"""The single place engines are constructed and looked up."""

from collections.abc import Iterable, Mapping

from songbird.config import GamesSettings
from songbird.games.base import Engine, GameMeta, UnknownGame
from songbird.games.battleship import BattleshipEngine
from songbird.games.blackjack import BlackjackEngine
from songbird.games.connect4 import Connect4Engine
from songbird.games.deathroll import DeathrollEngine
from songbird.games.hangman import MAX_WORD, MIN_WORD, HangmanEngine
from songbird.games.tictactoe import TicTacToeEngine
from songbird.games.words import load_words


def build_registry(settings: GamesSettings) -> dict[str, Engine]:
    """Construct one engine per kind. Games register here as they land."""
    return {
        "battleship": BattleshipEngine(),
        "blackjack": BlackjackEngine(),
        "connect4": Connect4Engine(),
        "deathroll": DeathrollEngine(),
        "deathroll_free": DeathrollEngine(free=True),
        "hangman": HangmanEngine(load_words(settings.hangman_list, lengths=range(MIN_WORD, MAX_WORD + 1))),
        "tictactoe": TicTacToeEngine(),
        "tictactoe_solo": TicTacToeEngine(solo=True),
    }


def validate_registry(registry: Mapping[str, Engine], disabled_games: Iterable[str]) -> None:
    unknown = sorted(set(disabled_games) - registry.keys())
    if unknown:
        raise ValueError(f"disabled_games names unknown games: {', '.join(unknown)}")

    for kind, engine in registry.items():
        if engine.meta.kind != kind:
            raise ValueError(f"registry key {kind!r} does not match meta.kind {engine.meta.kind!r}")
        if not engine.meta.name or not engine.meta.emoji:
            raise ValueError(f"game {kind!r} needs a name and an emoji")


def meta(registry: Mapping[str, Engine], kind: str) -> GameMeta:
    engine = registry.get(kind)
    if engine is None:
        raise UnknownGame(f"Unknown game: {kind}")
    return engine.meta


def enabled(registry: Mapping[str, Engine], disabled_games: Iterable[str], kind: str) -> bool:
    return kind in registry and kind not in set(disabled_games)


def all_enabled(registry: Mapping[str, Engine], disabled_games: Iterable[str]) -> list[GameMeta]:
    disabled = set(disabled_games)
    return [engine.meta for kind, engine in sorted(registry.items()) if kind not in disabled]
