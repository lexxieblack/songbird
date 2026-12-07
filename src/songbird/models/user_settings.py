from pydantic import BaseModel


class UserSettings(BaseModel):
    """The effective per-user settings, with defaults when no row exists."""

    chat_ephemeral: bool = True
    chat_search_enabled: bool = True
    memory_enabled: bool = True
    chat_hint_seen: bool = False
