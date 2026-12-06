from pydantic import BaseModel, Field


class AISettings(BaseModel):
    mention_enabled: bool = True
    reply_enabled: bool = True


class LoggingSettings(BaseModel):
    member_log_channel_id: int | None = None
    message_log_channel_id: int | None = None
    voice_log_channel_id: int | None = None


class ServerSettings(BaseModel):
    ai: AISettings = Field(default_factory=AISettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
