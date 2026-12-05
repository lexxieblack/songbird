from pydantic import BaseModel


class ConversationContext(BaseModel):
    user_id: int
    username: str
    display_name: str
    guild_id: int | None = None
    guild_name: str | None = None
    channel_name: str | None = None
