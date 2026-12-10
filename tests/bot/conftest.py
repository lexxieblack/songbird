from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from songbird.bot import SongbirdBot
from songbird.config import Settings
from songbird.games.battleship import BattleshipEngine
from songbird.games.blackjack import BlackjackEngine
from songbird.games.connect4 import Connect4Engine
from tests.support.bot_settings import make_bot_settings


@pytest.fixture
def bot(settings: Settings) -> SongbirdBot:
    services: Any = SimpleNamespace(
        management=None,
        guilds=SimpleNamespace(sync=AsyncMock()),
        bot_settings=SimpleNamespace(ensure=AsyncMock(return_value=make_bot_settings())),
        games={"battleship": BattleshipEngine(), "blackjack": BlackjackEngine(), "connect4": Connect4Engine()},
    )
    return SongbirdBot(settings, services)
