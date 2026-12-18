"""Validation shared by the Discord settings cog and the web dashboard.

Facts about Discord objects are passed in as Pydantic models so the same rules run in the bot process
(py-cord objects) and in the web process (REST payloads).
"""

from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict


class RoleFact(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    label: str
    is_default: bool
    managed: bool
    position: int


class ChannelFact(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    label: str
    text_like: bool
    is_thread: bool
    archived: bool
    locked: bool
    missing_permissions: tuple[str, ...]


def auto_roles_error(
    role_ids: Sequence[int],
    roles: Mapping[int, RoleFact],
    *,
    bot_can_manage_roles: bool,
    bot_top_role_position: int,
) -> str | None:
    """Return a user-facing reason the bot cannot assign these roles, or None."""
    if not role_ids:
        return None

    if not bot_can_manage_roles:
        return "I need the Manage Roles permission to assign auto-roles. Grant it and try again."

    missing = [role_id for role_id in role_ids if role_id not in roles]
    if missing:
        return "Some selected roles no longer exist. Reopen the panel and try again."

    unassignable = [
        roles[role_id]
        for role_id in role_ids
        if roles[role_id].is_default or roles[role_id].managed or roles[role_id].position >= bot_top_role_position
    ]
    if unassignable:
        labels = ", ".join(role.label for role in unassignable)
        return (
            "Songbird cannot assign these roles because they are above its highest role or managed by an integration: "
            f"{labels}. Move them below Songbird's highest role or remove them."
        )
    return None


def log_channel_error(
    channel_id: int,
    channel: ChannelFact | None,
    required: Sequence[str],
) -> str | None:
    """Return a user-facing reason the bot cannot log in this channel, or None."""
    if channel is None:
        return f"The configured channel <#{channel_id}> does not exist. Pick another channel."

    if not channel.text_like:
        return f"The configured channel {channel.label} is not a text, news, or thread channel."

    if channel.is_thread and channel.archived:
        return f"The configured thread {channel.label} is archived. Unarchive it and try again."

    if channel.is_thread and channel.locked:
        return f"The configured thread {channel.label} is locked. Unlock it and try again."

    required_permissions = list(required)
    if channel.is_thread and "send_messages" in required_permissions:
        required_permissions.remove("send_messages")
        required_permissions.append("send_messages_in_threads")

    missing = [permission for permission in required_permissions if permission in channel.missing_permissions]
    if missing:
        names = ", ".join(permission.replace("_", " ").title() for permission in missing)
        return f"The bot is missing required permissions in {channel.label}: {names}. Grant them and try again."
    return None
