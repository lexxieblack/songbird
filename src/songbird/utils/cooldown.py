from types import SimpleNamespace

import discord
from discord.ext import commands


async def check_cooldown(
    mapping: commands.CooldownMapping,
    user: discord.Member | discord.User,
    bot: discord.Bot,
) -> None:
    """Raise `CommandOnCooldown` when this user has spent the mapping's window. Owners are exempt."""
    if await bot.is_owner(user):
        return

    # CooldownMapping is typed for Message, but BucketType.user only reads `.author`.
    bucket = mapping.get_bucket(SimpleNamespace(author=user))  # type: ignore[arg-type]
    if (retry_after := bucket.update_rate_limit()) is not None:
        raise commands.CommandOnCooldown(bucket, retry_after, commands.BucketType.user)
