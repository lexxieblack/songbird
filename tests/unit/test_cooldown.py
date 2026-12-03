from types import SimpleNamespace
from typing import Any

import pytest
from discord.ext import commands

from songbird.utils.cooldown import check_cooldown

pytestmark = pytest.mark.discord


def _mapping(seconds: float = 10.0) -> commands.CooldownMapping:
    return commands.CooldownMapping.from_cooldown(1, seconds, commands.BucketType.user)


def _user(user_id: int) -> Any:
    return SimpleNamespace(id=user_id)


def test_first_use_passes_and_the_second_raises() -> None:
    mapping = _mapping()
    user = _user(1)

    check_cooldown(mapping, user)

    with pytest.raises(commands.CommandOnCooldown) as error:
        check_cooldown(mapping, user)
    assert 0 < error.value.retry_after <= 10


def test_buckets_are_per_user() -> None:
    mapping = _mapping()

    check_cooldown(mapping, _user(1))
    check_cooldown(mapping, _user(2))
