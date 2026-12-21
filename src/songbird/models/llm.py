from pydantic import BaseModel, Field

from songbird.db.models.base import BaseRequestModel


class LLMInlineImage(BaseRequestModel):
    mime_type: str
    data: bytes


class LLMContextMessage(BaseModel):
    role: str
    content: str


class LLMRequest(BaseModel):
    system_prompt: str | None = None
    user_prompt: str
    context_messages: list[LLMContextMessage] | None = None
    images: list[LLMInlineImage] = Field(default_factory=list)
    search_enabled: bool = True


class LLMSource(BaseModel):
    url: str
    title: str | None = None


class LLMResult(BaseModel):
    text: str
    sources: list[LLMSource] = Field(default_factory=list)
    failed_urls: list[str] = Field(default_factory=list)
    urls_requested: bool = False
    url_context_attempted: bool = False
    urls_read: bool = False
