from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from songbird.bot import SongbirdBot
from songbird.config import Settings


@pytest.fixture
def bot(settings: Settings) -> SongbirdBot:
    services: Any = SimpleNamespace(management=None, guilds=SimpleNamespace(sync=AsyncMock()))
    return SongbirdBot(settings, services)
