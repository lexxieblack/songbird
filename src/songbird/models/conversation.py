from enum import StrEnum

from pydantic import BaseModel

from songbird.db.models.chat.conversation import ConversationScope


class ChatSource(StrEnum):
    DM = "dm"
    COMMAND = "command"
    MENTION = "mention"
    REPLY = "reply"


class MemoryAction(StrEnum):
    SAVED = "saved"
    UPDATED = "updated"


class ConversationContext(BaseModel):
    user_id: int
    username: str
    display_name: str
    guild_id: int | None = None
    guild_name: str | None = None
    channel_name: str | None = None
    scope: ConversationScope = ConversationScope.USER
    source: ChatSource = ChatSource.DM


class ChatResult(BaseModel):
    text: str
    memory_id: int | None = None
    memory_action: MemoryAction | None = None
