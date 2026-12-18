"""Discord permission bit checks shared by session access and the OAuth guild map.

Kept free of Django imports so it can be unit tested on its own.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict

ADMINISTRATOR = 1 << 3
VIEW_CHANNEL = 1 << 10


class Access(BaseModel):
    model_config = ConfigDict(frozen=True)

    guild_id: int
    user_id: int
    permissions: int

    @property
    def is_admin(self) -> bool:
        return bool(self.permissions & ADMINISTRATOR)

    @property
    def can_view(self) -> bool:
        return bool(self.permissions & (VIEW_CHANNEL | ADMINISTRATOR))


def resolve_access(
    guilds: dict[str, int],
    discord_user: dict[str, Any] | None,
    guild_id: int,
    *,
    active: bool,
) -> Access | None:
    """Session guild map plus live guild presence -> access, or None.

    ``guilds`` is the map stored at login: guild id string to the user's permission bitfield
    computed by Discord. ``active`` is whether Songbird is still in that guild.
    """
    if discord_user is None or "id" not in discord_user or not active:
        return None
    permissions = guilds.get(str(guild_id))
    if permissions is None:
        return None
    access = Access(guild_id=guild_id, user_id=int(discord_user["id"]), permissions=int(permissions))
    return access if access.can_view else None
