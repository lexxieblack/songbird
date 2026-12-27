from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from songbird.bot import SongbirdBot
from songbird.config import Settings
from tests.support.bot_settings import make_bot_settings

_KINDS = [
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
]


@pytest.fixture
def bot(settings: Settings) -> SongbirdBot:
    services: Any = SimpleNamespace(
        management=None,
        guilds=SimpleNamespace(sync=AsyncMock()),
        bot_settings=SimpleNamespace(ensure=AsyncMock(return_value=make_bot_settings())),
        game=SimpleNamespace(kinds=lambda: list(_KINDS)),
    )
    return SongbirdBot(settings, services)
