from pydantic import BaseModel


class LLMContextMessage(BaseModel):
    role: str
    content: str


class LLMRequest(BaseModel):
    system_prompt: str | None = None
    user_prompt: str
    context_messages: list[LLMContextMessage] | None = None
    search_enabled: bool = True
