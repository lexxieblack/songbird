"""Chat orchestration for DMs and guild conversations."""

from structlog import BoundLogger

from songbird.config import Settings
from songbird.db.models.chat.conversation import Conversation
from songbird.db.models.chat.exceptions import ChatSaveError, ChatUnavailableError, EmptyMessageError
from songbird.db.models.chat.message import CreateMessage, Message, MessageRole
from songbird.db.session import Database, Repositories
from songbird.models.conversation import ConversationContext
from songbird.models.llm import LLMContextMessage, LLMRequest
from songbird.services.llm import LLMService
from songbird.utils.logging import get_logger
from songbird.utils.prompts import build_user_context, get_system_prompt


class ChatService:
    def __init__(
        self,
        db: Database,
        llm: LLMService,
        settings: Settings,
        logger: BoundLogger | None = None,
    ) -> None:
        self.db = db
        self.llm = llm
        self.settings = settings
        self.logger = logger or get_logger(__name__)

    async def reply(self, *, context: ConversationContext, message: str) -> str:
        if not message or not message.strip():
            raise EmptyMessageError()

        self.logger.info(
            "Chat started",
            user_id=context.user_id,
            username=context.username,
            guild_id=context.guild_id,
            message=message,
        )

        async with self.db.session() as repos:
            conversation = await self._resolve_conversation(repos, context)
            messages = await repos.messages.get_newest(conversation.id, self.settings.llm.message_count)
            profile = await repos.profiles.find(context.user_id) if context.guild_id is None else None
            request = self._build_request(context, messages, profile.memory if profile else None, message)

        try:
            reply = await self.llm.call(request)
        except Exception as e:
            raise ChatUnavailableError() from e

        if not reply or not reply.strip():
            self.logger.warning("Empty LLM response, skipping save", user_id=context.user_id, username=context.username)
            return ""

        user_prompt = self._format_user_message(context, message)
        try:
            async with self.db.session() as repos:
                await repos.messages.create(
                    CreateMessage(
                        conversation_id=conversation.id,
                        role=MessageRole.USER,
                        content=user_prompt,
                        author_id=context.user_id,
                    )
                )
                await repos.messages.create(
                    CreateMessage(
                        conversation_id=conversation.id,
                        role=MessageRole.MODEL,
                        content=reply,
                    )
                )
                await repos.messages.trim(conversation.id, self.settings.db.retention_count)
        except Exception as e:
            raise ChatSaveError() from e

        self.logger.info("Chat saved", user_id=context.user_id, username=context.username, guild_id=context.guild_id)
        return reply

    async def history(self, *, user_id: int) -> list[Message]:
        async with self.db.session() as repos:
            conversation = await repos.conversations.find_dm(user_id)
            if conversation is None:
                return []
            return await repos.messages.get_all(conversation.id)

    async def clear(self, *, user_id: int) -> int:
        async with self.db.session() as repos:
            conversation = await repos.conversations.find_dm(user_id)
            if conversation is None:
                return 0
            return await repos.messages.delete_all(conversation.id)

    async def delete_last(self, *, user_id: int) -> bool:
        async with self.db.session() as repos:
            conversation = await repos.conversations.find_dm(user_id)
            if conversation is None:
                return False
            return await repos.messages.delete_last(conversation.id)

    async def _resolve_conversation(self, repos: Repositories, context: ConversationContext) -> Conversation:
        if context.guild_id is None:
            await repos.users.touch(context.user_id)
            return await repos.conversations.get_or_create_dm(context.user_id)

        guild = await repos.guilds.find(context.guild_id)
        if guild is None or guild.left_at is not None:
            await repos.guilds.mark_joined(context.guild_id)
        await repos.users.touch(context.user_id)
        return await repos.conversations.get_or_create_guild(context.guild_id)

    def _build_request(
        self,
        context: ConversationContext,
        messages: list[Message],
        profile_memory: str | None,
        message: str,
    ) -> LLMRequest:
        system_prompt = "\n".join(
            [
                get_system_prompt(self.settings.llm.system_prompt_path),
                self._context_text(context, profile_memory),
            ]
        )
        context_messages = [LLMContextMessage(role=item.role.value, content=item.content) for item in reversed(messages)]
        return LLMRequest(
            system_prompt=system_prompt,
            user_prompt=self._format_user_message(context, message),
            context_messages=context_messages or None,
        )

    def _context_text(self, context: ConversationContext, profile_memory: str | None) -> str:
        if context.guild_id is not None:
            return f"\nServer Name: {context.guild_name}"

        user_context = build_user_context(
            user_id=context.user_id,
            username=context.username,
            guild_name=context.guild_name,
            channel_name=context.channel_name,
        )
        parts = ["\nUser Context:", user_context]
        if profile_memory:
            parts.append(f"\nInformation provided by the user:\n{profile_memory}")
        return "\n".join(parts)

    @staticmethod
    def _format_user_message(context: ConversationContext, message: str) -> str:
        if context.guild_id is None:
            return message
        return (
            f"{context.display_name} (ID: {context.user_id}, username: {context.username}) "
            f"in channel {context.channel_name} said:\n" + message
        )
