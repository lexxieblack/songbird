from pydantic import BaseModel, Field


class LLMContextMessage(BaseModel):
    role: str
    content: str


class LLMRequest(BaseModel):
    system_prompt: str | None = None
    user_prompt: str
    context_messages: list[LLMContextMessage] | None = None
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
