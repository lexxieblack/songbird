from enum import StrEnum

from pydantic import BaseModel, Field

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


class ChatAttachment(BaseModel):
    """A text file the model attached to its reply. Not yet persisted."""

    filename: str
    content: str


class ChatResult(BaseModel):
    text: str
    attachments: list[ChatAttachment] = Field(default_factory=list)
    memory_id: int | None = None
    memory_action: MemoryAction | None = None
