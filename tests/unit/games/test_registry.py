"""Registry construction and enablement lookups."""

import pytest
from tests.support.games import DummyEngine, make_games_settings

from songbird.games.base import GameMeta
from songbird.games.registry import validate_registry


def test_build_registry_contains_the_shipped_games() -> None:
    from songbird.games.registry import build_registry

    assert set(build_registry(make_games_settings())) == {
        "battleship",
        "blackjack",
        "connect4",
        "deathroll",
        "deathroll_free",
        "hangman",
        "portau",
        "portau_solo",
        "tictactoe",
        "tictactoe_solo",
    }


def test_validate_registry_accepts_an_empty_registry() -> None:
    validate_registry({}, [])


def test_validate_registry_rejects_unknown_disabled_games() -> None:
    with pytest.raises(ValueError, match="unknown games"):
        validate_registry({}, ["nope"])


def test_validate_registry_rejects_a_key_that_disagrees_with_meta() -> None:
    class WrongMeta(DummyEngine):
        meta = GameMeta(kind="other", name="Other", emoji="🧪")

    with pytest.raises(ValueError, match="does not match"):
        validate_registry({"dummy": WrongMeta()}, [])


def test_game_meta_rejects_an_empty_name() -> None:
    with pytest.raises(ValueError):
        GameMeta(kind="dummy", name="", emoji="🧪")
