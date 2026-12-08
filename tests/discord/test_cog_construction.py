"""Each registered extension imports and its cog constructs against a fake bot."""

import importlib
from typing import Any, cast

import pytest

from songbird.bot import SongbirdBot
from songbird.cogs import EXTENSIONS
from songbird.cogs.base import BaseCog

pytestmark = pytest.mark.discord


def _cogs(bot: SongbirdBot) -> list[object]:
    # FakeBot stores cogs in a list; SongbirdBot annotates a dict.
    return cast(list[object], cast(Any, bot).cogs)


@pytest.mark.parametrize("extension", EXTENSIONS)
def test_extension_setup_constructs_one_cog(extension: str, fake_bot: SongbirdBot) -> None:
    module = importlib.import_module(extension)
    module.setup(fake_bot)

    cogs = _cogs(fake_bot)
    assert len(cogs) == 1
    assert isinstance(cogs[0], BaseCog)


@pytest.mark.parametrize("extension", EXTENSIONS)
def test_every_command_runs_under_the_ban_hook(extension: str, fake_bot: SongbirdBot) -> None:
    module = importlib.import_module(extension)
    module.setup(fake_bot)

    cog = _cogs(fake_bot)[0]
    assert isinstance(cog, BaseCog)
    assert list(cog.get_commands())  # every extension registers something
    # No cog may shadow the base hook, or its commands would skip the ban check.
    assert type(cog).cog_before_invoke is BaseCog.cog_before_invoke
