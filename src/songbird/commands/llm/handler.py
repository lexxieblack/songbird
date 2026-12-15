from songbird.models.attachments import AttachmentBatch
from songbird.models.llm import LLMRequest, LLMResult
from songbird.services.llm import LLMService, LLMToolset
from songbird.utils.logging import get_logger
from songbird.utils.prompts import load_prompt


class LLMHandler:
    def __init__(
        self,
        llm_service: LLMService,
        system_prompt_path: str,
        *,
        reload: bool = False,
        search_enabled: bool = True,
        empty_result: str | None = "Error: no text provided",
        error_result: str = "Error: failed to generate response",
    ) -> None:
        self.llm = llm_service
        self.system_prompt_path = system_prompt_path
        self.reload = reload
        self.search_enabled = search_enabled
        self.empty_result = empty_result
        self.error_result = error_result
        self.logger = get_logger(__name__)

    async def generate(
        self,
        message: str,
        *,
        toolset: LLMToolset | None = None,
        attachments: AttachmentBatch | None = None,
    ) -> LLMResult | None:
        attachment_block = attachments.prompt_block() if attachments is not None else ""
        prompt_parts = [part for part in (message, attachment_block) if part and part.strip()]
        user_prompt = "\n\n".join(prompt_parts)
        if not user_prompt:
            self.logger.warning("Missing text")
            return None if self.empty_result is None else LLMResult(text=self.empty_result)

        llm_request = LLMRequest(
            user_prompt=user_prompt,
            system_prompt=load_prompt(self.system_prompt_path, reload=self.reload),
            images=attachments.inline_images if attachments is not None else [],
            search_enabled=self.search_enabled,
        )

        try:
            self.logger.info("Generating response", text_length=len(message))
            return await self.llm.call(llm_request, toolset=toolset)
        except Exception as e:
            self.logger.exception("Failed to generate response", error=e)
            return LLMResult(text=self.error_result)
