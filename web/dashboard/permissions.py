"""Session-based Discord guild authorization for every guild view and write."""

from collections.abc import Callable
from functools import wraps
from typing import Any

from asgiref.sync import sync_to_async
from django.db import connection
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import urlencode

from dashboard import queries
from dashboard.access import ADMINISTRATOR, Access, resolve_access
from dashboard.oauth import current_discord_guild_meta, current_discord_guilds, current_discord_user

ACCESS_DENIED_MESSAGE = "You do not have access to that server."
GuildAccess = Access


def request_access(request: Any) -> GuildAccess:
    """The access resolved by @guild_required; only call inside decorated views."""
    access: GuildAccess = request.guild_access
    return access


def guild_hue(guild_id: int) -> int:
    """Stable per-guild accent hue, independent of the icon or external lookups."""
    return (guild_id * 37) % 360


def login_required_async(view: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(view)
    async def wrapper(request: Any, *args: Any, **kwargs: Any) -> HttpResponse:
        user = await request.auser()
        if not user.is_authenticated:
            return redirect(f"/accounts/login/?{urlencode({'next': request.get_full_path()})}")
        return await view(request, *args, **kwargs)

    return wrapper


def _guild_is_active(guild_id: int) -> bool:
    with connection.cursor() as cursor:
        row = queries.guild_row(cursor, guild_id)
    return row is not None and row["left_at"] is None


async def resolve_guild_access(request: Any, guild_id: int) -> GuildAccess | None:
    discord_user = current_discord_user(request)
    if discord_user is None:
        return None
    guilds = current_discord_guilds(request)
    if str(guild_id) not in guilds:
        return None
    active = await sync_to_async(_guild_is_active, thread_sensitive=True)(guild_id)
    return resolve_access(guilds, discord_user, guild_id, active=active)


def guild_required(admin: bool = False) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorator(view: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view)
        @login_required_async
        async def wrapper(request: Any, guild_id: int, *args: Any, **kwargs: Any) -> HttpResponse:
            access = await resolve_guild_access(request, guild_id)
            if access is None or (admin and not access.is_admin):
                response: HttpResponse = render(request, "dashboard/403.html", {"nav": await build_nav(request)})
                response.status_code = 403
                return response
            request.guild_access = access
            return await view(request, guild_id, *args, **kwargs)

        return wrapper

    return decorator


async def build_nav(request: Any) -> dict[str, Any]:
    """Sidebar data from the session only: no Discord or database calls per request."""
    user = current_discord_user(request)
    if user is None:
        return {"guilds": [], "user": None}
    guilds = current_discord_guilds(request)
    meta = current_discord_guild_meta(request)
    path = request.path
    if path.startswith("/me"):
        section = "me"
    elif path.endswith("/settings/"):
        section = "settings"
    elif path.startswith("/guilds/") and path != "/guilds/":
        section = "overview"
    elif path == "/guilds/":
        section = "guilds"
    else:
        section = ""
    entries: list[dict[str, Any]] = []
    for guild_id, permissions in guilds.items():
        guild_meta = meta.get(guild_id, {})
        name = str(guild_meta.get("name") or f"Server {guild_id}")
        icon = guild_meta.get("icon")
        entries.append(
            {
                "id": int(guild_id),
                "name": name,
                "icon_url": f"https://cdn.discordapp.com/icons/{guild_id}/{icon}.png?size=64" if icon else None,
                "is_admin": bool(permissions & ADMINISTRATOR),
            }
        )
    entries.sort(key=lambda entry: (not entry["is_admin"], entry["name"].lower()))
    return {"guilds": entries, "user": user, "path": path, "section": section, "hue": 345}


async def build_guild_nav(request: Any, guild_id: int, access: GuildAccess) -> dict[str, Any]:
    nav = await build_nav(request)
    meta = current_discord_guild_meta(request).get(str(guild_id), {})
    icon = meta.get("icon")
    nav["guild"] = {
        "id": guild_id,
        "name": str(meta.get("name") or f"Server {guild_id}"),
        "icon_url": f"https://cdn.discordapp.com/icons/{guild_id}/{icon}.png?size=128" if icon else None,
    }
    nav["is_admin"] = access.is_admin
    nav["hue"] = guild_hue(guild_id)
    return nav


def require_login_sync(view: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator for non-async views (none today); kept for symmetry with Django conventions."""
    return login_required_async(view)


def redirect_to(path: str) -> HttpResponse:
    return redirect(path)
