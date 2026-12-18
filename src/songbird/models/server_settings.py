from pydantic import BaseModel, Field


class AISettings(BaseModel):
    mention_enabled: bool = True
    reply_enabled: bool = True


class NetWatchSettings(BaseModel):
    member_log_channel_id: int | None = None
    message_log_channel_id: int | None = None
    voice_log_channel_id: int | None = None
    message_log_ignored_channel_ids: list[int] = Field(default_factory=list)
    voice_log_ignored_channel_ids: list[int] = Field(default_factory=list)


class RolesSettings(BaseModel):
    auto_role_ids: list[int] = Field(default_factory=list)
    keep_roles_enabled: bool = False


class ServerSettings(BaseModel):
    ai: AISettings = Field(default_factory=AISettings)
    netwatch: NetWatchSettings = Field(default_factory=NetWatchSettings)
    roles: RolesSettings = Field(default_factory=RolesSettings)
