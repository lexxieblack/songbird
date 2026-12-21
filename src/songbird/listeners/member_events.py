"""Shared ban detection for member-removal listeners."""

import asyncio

from cachetools import TTLCache

# A ban and a member-remove can arrive in either order. Mark bans briefly and let
# removal handlers wait so they can tell a ban apart from a normal leave.
BANNED: TTLCache[tuple[int, int], bool] = TTLCache(maxsize=4096, ttl=30)
BAN_WAIT_SECONDS = 1.0


def mark_banned(guild_id: int, user_id: int) -> None:
    BANNED[(guild_id, user_id)] = True


async def is_ban(guild_id: int, user_id: int) -> bool:
    """Wait out the event race, then report without consuming the marker."""
    await asyncio.sleep(BAN_WAIT_SECONDS)
    return BANNED.get((guild_id, user_id), False)
