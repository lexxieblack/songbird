"""Discord OAuth identity and guild-permission storage in the session."""

from typing import Any

import httpx
from django.db import connection

from dashboard import queries
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

SESSION_GUILDS = "discord_guilds"
SESSION_GUILD_META = "discord_guild_meta"
SESSION_USER = "discord_user"

DISCORD_API = "https://discord.com/api/v10"


def fetch_discord_guilds(token: str) -> dict[str, dict[str, Any]]:
    """Guild id -> {permissions, name, icon} from the OAuth token's guild list."""
    with httpx.Client(timeout=5.0) as client:
        response = client.get(
            f"{DISCORD_API}/users/@me/guilds",
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        return {
            str(item["id"]): {
                "permissions": int(item.get("permissions", 0)),
                "name": str(item.get("name") or ""),
                "icon": item.get("icon"),
            }
            for item in response.json()
        }


def filter_active_guilds(guilds: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    with connection.cursor() as cursor:
        active = set(queries.active_guild_ids(cursor))
    return {guild_id: data for guild_id, data in guilds.items() if int(guild_id) in active}


def store_identity(
    request: Any,
    *,
    token: str,
    discord_user_id: int,
    extra_data: dict[str, Any],
) -> bool:
    """Fetch the user's guilds and keep the Discord ones Songbird is in. Returns False on failure."""
    try:
        guilds = filter_active_guilds(fetch_discord_guilds(token))
    except Exception:
        logger.exception("Could not load Discord guilds at login", discord_user_id=discord_user_id)
        return False

    request.session[SESSION_GUILDS] = {guild_id: int(data["permissions"]) for guild_id, data in guilds.items()}
    request.session[SESSION_GUILD_META] = {
        guild_id: {"name": str(data.get("name") or ""), "icon": data.get("icon")} for guild_id, data in guilds.items()
    }
    request.session[SESSION_USER] = {
        "id": int(discord_user_id),
        "username": extra_data.get("username") or "",
        "global_name": extra_data.get("global_name") or "",
        "avatar": extra_data.get("avatar") or "",
    }
    return True


def current_discord_user(request: Any) -> dict[str, Any] | None:
    user = request.session.get(SESSION_USER)
    return user if isinstance(user, dict) and "id" in user else None


def current_discord_guilds(request: Any) -> dict[str, int]:
    raw = request.session.get(SESSION_GUILDS)
    if not isinstance(raw, dict):
        return {}
    return {str(key): int(value) for key, value in raw.items()}


def current_discord_guild_meta(request: Any) -> dict[str, dict[str, Any]]:
    """Guild names and icons captured at login so the sidebar never calls Discord per request."""
    raw = request.session.get(SESSION_GUILD_META)
    if not isinstance(raw, dict):
        return {}
    return {str(key): value for key, value in raw.items() if isinstance(value, dict)}


def discord_user_id(request: Any) -> int | None:
    user = current_discord_user(request)
    return int(user["id"]) if user else None


def on_user_logged_in(sender: Any, request: Any, user: Any, **kwargs: Any) -> None:  # noqa: ARG001 - signal signature
    """Returning logins skip pre_social_login, so refresh the identity here if it is missing."""
    if current_discord_user(request) is not None and SESSION_GUILDS in request.session and SESSION_GUILD_META in request.session:
        return
    from allauth.socialaccount.models import SocialAccount, SocialToken

    account = SocialAccount.objects.filter(user=user, provider="discord").first()  # pyright: ignore[reportAttributeAccessIssue]
    if account is None:
        return
    token = SocialToken.objects.filter(account=account).first()  # pyright: ignore[reportAttributeAccessIssue]
    if token is None:
        return
    store_identity(request, token=token.token, discord_user_id=int(account.uid), extra_data=dict(account.extra_data))
