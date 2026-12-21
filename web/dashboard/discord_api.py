"""Discord REST lookups made with the bot token, cached briefly per process."""

from collections.abc import Iterable, Sequence
from typing import Any

import httpx
from cachetools import TTLCache
from django.conf import settings

from songbird.services.server_settings_validation import ChannelFact, RoleFact
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

API = "https://discord.com/api/v10"

ADMINISTRATOR = 1 << 3
MANAGE_ROLES = 1 << 28
VIEW_CHANNEL = 1 << 10
SEND_MESSAGES = 1 << 11
EMBED_LINKS = 1 << 14
ATTACH_FILES = 1 << 15
SEND_MESSAGES_IN_THREADS = 1 << 38

LOG_CHANNEL_PERMISSIONS = ("view_channel", "send_messages", "embed_links", "attach_files")

_PERMISSION_BITS = {
    "view_channel": VIEW_CHANNEL,
    "send_messages": SEND_MESSAGES,
    "embed_links": EMBED_LINKS,
    "attach_files": ATTACH_FILES,
    "send_messages_in_threads": SEND_MESSAGES_IN_THREADS,
}

_cache: TTLCache[str, Any] = TTLCache(maxsize=256, ttl=60)


def clear_cache() -> None:
    _cache.clear()


def _get(path: str) -> Any:
    headers = {"Authorization": f"Bot {settings.DISCORD_TOKEN}"}
    with httpx.Client(timeout=5.0, headers=headers) as client:
        response = client.get(f"{API}{path}")
        response.raise_for_status()
        return response.json()


def _cached(key: str, loader: Any) -> Any:
    if key in _cache:
        return _cache[key]
    try:
        value = loader()
    except Exception:
        logger.warning("Discord lookup failed", key=key)
        value = None
    _cache[key] = value
    return value


def guild_detail(guild_id: int) -> dict[str, Any] | None:
    value: dict[str, Any] | None = _cached(f"guild:{guild_id}", lambda: _get(f"/guilds/{guild_id}"))
    return value


def guild_roles(guild_id: int) -> list[dict[str, Any]]:
    return _cached(f"roles:{guild_id}", lambda: _get(f"/guilds/{guild_id}/roles")) or []


def guild_channels(guild_id: int) -> list[dict[str, Any]]:
    return _cached(f"channels:{guild_id}", lambda: _get(f"/guilds/{guild_id}/channels")) or []


def bot_member(guild_id: int) -> dict[str, Any] | None:
    value: dict[str, Any] | None = _cached(f"member:@me:{guild_id}", lambda: _get(f"/guilds/{guild_id}/members/@me"))
    return value


def member_profiles(guild_id: int, user_ids: Iterable[int]) -> dict[int, dict[str, str]]:
    """Display name and avatar URL for guild members, keyed by user id."""
    wanted = set(user_ids)
    if not wanted:
        return {}

    def load() -> dict[int, dict[str, str]]:
        members = _get(f"/guilds/{guild_id}/members?limit=1000") or []
        return {int(member["user"]["id"]): _profile(member) for member in members if "user" in member}

    profiles = _cached(f"members:{guild_id}", load)
    found = {int(key): value for key, value in profiles.items() if int(key) in wanted} if profiles else {}

    for user_id in wanted - found.keys():
        member = _cached(f"member:{guild_id}:{user_id}", lambda uid=user_id: _get(f"/guilds/{guild_id}/members/{uid}"))
        if member and "user" in member:
            found[user_id] = _profile(member)
    return found


def member_names(guild_id: int, user_ids: Iterable[int]) -> dict[int, str]:
    return {user_id: profile["name"] for user_id, profile in member_profiles(guild_id, user_ids).items()}


def _display_name(member: dict[str, Any]) -> str:
    user = member.get("user", {})
    return str(member.get("nick") or user.get("global_name") or user.get("username") or "Unknown member")


def _profile(member: dict[str, Any]) -> dict[str, str]:
    user = member.get("user", {})
    user_id = str(user.get("id") or "0")
    avatar = user.get("avatar")
    if avatar:
        avatar_url = f"https://cdn.discordapp.com/avatars/{user_id}/{avatar}.png?size=64"
    else:
        try:
            default_index = (int(user_id) >> 22) % 6
        except ValueError:
            default_index = 0
        avatar_url = f"https://cdn.discordapp.com/embed/avatars/{default_index}.png"
    return {"name": _display_name(member), "avatar": avatar_url}


def _permissions(guild: dict[str, Any], roles: list[dict[str, Any]], member: dict[str, Any]) -> int:
    if str(member.get("user", {}).get("id")) == str(guild.get("owner_id")):
        return ADMINISTRATOR

    everyone = next((role for role in roles if str(role["id"]) == str(guild["id"])), None)
    base = int(everyone["permissions"]) if everyone else 0
    member_role_ids = {str(role_id) for role_id in member.get("roles", [])}
    for role in roles:
        if str(role["id"]) in member_role_ids:
            base |= int(role["permissions"])
    if base & ADMINISTRATOR:
        return ADMINISTRATOR
    return base


def _apply_overwrites(base: int, channel: dict[str, Any], guild_id: int, member: dict[str, Any], role_ids: set[str]) -> int:
    if base & ADMINISTRATOR:
        return base
    perms = base
    overwrites = channel.get("permission_overwrites") or []
    everyone = [o for o in overwrites if str(o["id"]) == str(guild_id)]
    role_overwrites = [o for o in overwrites if str(o["id"]) in role_ids]
    member_overwrites = [o for o in overwrites if str(o["id"]) == str(member.get("user", {}).get("id"))]

    def apply(current: int, entries: list[dict[str, Any]]) -> int:
        allow = 0
        deny = 0
        for entry in entries:
            allow |= int(entry.get("allow", 0))
            deny |= int(entry.get("deny", 0))
        return (current & ~deny) | allow

    perms = apply(perms, everyone)
    perms = apply(perms, role_overwrites)
    perms = apply(perms, member_overwrites)
    return perms


def channel_facts(guild_id: int, required: Sequence[str] = LOG_CHANNEL_PERMISSIONS) -> dict[int, ChannelFact]:
    """Channel facts with the bot's missing permissions, keyed by channel id."""
    guild = guild_detail(guild_id)
    member = bot_member(guild_id)
    channels = guild_channels(guild_id)
    if guild is None or member is None:
        return {}

    base = _permissions(guild, guild_roles(guild_id), member)
    role_ids = {str(role_id) for role_id in member.get("roles", [])}
    facts: dict[int, ChannelFact] = {}
    for channel in channels:
        channel_id = int(channel["id"])
        channel_type = int(channel.get("type", 0))
        perms = _apply_overwrites(base, channel, guild_id, member, role_ids)
        missing = tuple(permission for permission in required if not (perms & _PERMISSION_BITS.get(permission, 0)))
        facts[channel_id] = ChannelFact(
            id=channel_id,
            label=f"#{channel.get('name', channel_id)}",
            text_like=channel_type in (0, 5),
            is_thread=channel_type in (10, 11, 12),
            archived=bool(channel.get("thread_metadata", {}).get("archived", False)),
            locked=bool(channel.get("thread_metadata", {}).get("locked", False)),
            missing_permissions=missing,
        )
    return facts


def selectable_channels(guild_id: int) -> list[dict[str, Any]]:
    channels = [channel for channel in guild_channels(guild_id) if int(channel.get("type", 0)) in (0, 5)]
    return sorted(
        channels, key=lambda channel: (int(channel.get("parent_id") or 0), int(channel.get("position", 0)), channel.get("name", ""))
    )


def role_facts(guild_id: int) -> tuple[dict[int, RoleFact], bool, int]:
    """Role facts plus the bot's Manage Roles capability and its highest role position."""
    roles = guild_roles(guild_id)
    member = bot_member(guild_id)
    guild = guild_detail(guild_id)
    facts = {
        int(role["id"]): RoleFact(
            id=int(role["id"]),
            label=f"@{role.get('name', role['id'])}",
            is_default=int(role["id"]) == guild_id,
            managed=bool(role.get("managed", False)),
            position=int(role.get("position", 0)),
        )
        for role in roles
    }
    if member is None or guild is None:
        return facts, False, 0
    base = _permissions(guild, roles, member)
    top_position = max(
        (int(role.get("position", 0)) for role in roles if str(role["id"]) in {str(r) for r in member.get("roles", [])}),
        default=0,
    )
    return facts, bool(base & MANAGE_ROLES) or bool(base & ADMINISTRATOR), top_position


def role_names(guild_id: int) -> dict[int, str]:
    return {int(role["id"]): str(role.get("name", role["id"])) for role in guild_roles(guild_id)}


def channel_names(guild_id: int) -> dict[int, str]:
    return {int(channel["id"]): f"#{channel.get('name', channel['id'])}" for channel in guild_channels(guild_id)}
