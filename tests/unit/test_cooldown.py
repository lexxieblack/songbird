from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest
from discord.ext import commands

from songbird.utils.cooldown import check_cooldown

pytestmark = pytest.mark.discord


class _Bot:
    def __init__(self, owner_id: int | None = None) -> None:
        self.owner_id = owner_id

    async def is_owner(self, user: discord.User) -> bool:
        return self.owner_id == user.id


def _bot(owner_id: int | None = None) -> discord.Bot:
    return cast(discord.Bot, _Bot(owner_id))


def _mapping(seconds: float = 10.0) -> commands.CooldownMapping:
    return commands.CooldownMapping.from_cooldown(1, seconds, commands.BucketType.user)


def _user(user_id: int) -> Any:
    return SimpleNamespace(id=user_id)


async def test_first_use_passes_and_the_second_raises() -> None:
    mapping = _mapping()
    user = _user(1)

    await check_cooldown(mapping, user, _bot())

    with pytest.raises(commands.CommandOnCooldown) as error:
        await check_cooldown(mapping, user, _bot())
    assert 0 < error.value.retry_after <= 10


async def test_buckets_are_per_user() -> None:
    mapping = _mapping()

    await check_cooldown(mapping, _user(1), _bot())
    await check_cooldown(mapping, _user(2), _bot())


async def test_the_owner_is_never_rate_limited() -> None:
    mapping = _mapping()
    owner = _user(1)
    bot = _bot(owner_id=1)

    for _ in range(5):
        await check_cooldown(mapping, owner, bot)
