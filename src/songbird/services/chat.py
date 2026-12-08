"""Chat orchestration for the shared user conversation and guild conversations."""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from structlog import BoundLogger

from songbird.config import Settings
from songbird.db.models.chat.conversation import Conversation, ConversationScope
from songbird.db.models.chat.exceptions import ChatSaveError, ChatUnavailableError, EmptyMessageError
from songbird.db.models.chat.message import CreateMessage, Message, MessageRole
from songbird.db.session import Database, Repositories
from songbird.models.conversation import ChatResult, ConversationContext
from songbird.models.llm import LLMContextMessage, LLMRequest
from songbird.services.llm import LLMService
from songbird.services.memory import MemoryService
from songbird.services.memory_tools import MemoryToolset
from songbird.services.user_settings import UserSettingsService
from songbird.utils.logging import get_logger
from songbird.utils.prompts import build_context_block, get_system_prompt


class ChatService:
    def __init__(
        self,
        db: Database,
        llm: LLMService,
        settings: Settings,
        user_settings: UserSettingsService,
        memory: MemoryService,
        logger: BoundLogger | None = None,
    ) -> None:
        self.db = db
        self.llm = llm
        self.settings = settings
        self.user_settings = user_settings
        self.memory = memory
        self.logger = logger or get_logger(__name__)
        # ponytail: in-process only. A second bot process or worker would need a database lock.
        self._save_locks: dict[UUID, asyncio.Lock] = {}

    async def reply(self, *, context: ConversationContext, message: str) -> ChatResult:
        if not message or not message.strip():
            raise EmptyMessageError()

        self.logger.info(
            "Chat started",
            user_id=context.user_id,
            username=context.username,
            guild_id=context.guild_id,
            scope=context.scope.value,
            source=context.source.value,
        )

        user_settings = await self.user_settings.get(context.user_id)
        memory_block = ""
        if context.scope is ConversationScope.USER and user_settings.memory_enabled:
            memory_block, _ = await self.memory.prompt_block(context.user_id)

        async with self.db.session() as repos:
            conversation = await self._resolve_conversation(repos, context)
            messages = await repos.messages.get_newest(conversation.id, self.settings.llm.message_count)
            search_enabled = user_settings.chat_search_enabled if context.scope is ConversationScope.USER else True
            request = self._build_request(context, messages, memory_block, message, search_enabled)

        toolset = (
            MemoryToolset(self.memory, context.user_id)
            if context.scope is ConversationScope.USER and user_settings.memory_enabled
            else None
        )

        try:
            result = await self.llm.call(request, toolset=toolset)
        except Exception as e:
            raise ChatUnavailableError() from e

        reply = result.text
        if not reply.strip():
            self.logger.warning("Empty LLM response, skipping save", user_id=context.user_id, username=context.username)
            return ChatResult(text="")

        user_prompt = self._format_user_message(context, message)
        lock = self._save_locks.setdefault(conversation.id, asyncio.Lock())
        try:
            async with lock, self.db.session() as repos:
                user_message = await repos.messages.create(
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
                        reply_to_id=user_message.id,
                    )
                )
                await repos.messages.trim(conversation.id, self.settings.db.retention_count)
        except Exception as e:
            raise ChatSaveError() from e

        last_write = toolset.last_write if toolset is not None else None
        self.logger.info(
            "Chat saved",
            user_id=context.user_id,
            username=context.username,
            guild_id=context.guild_id,
            scope=context.scope.value,
            memory_id=last_write[0] if last_write is not None else None,
        )
        return ChatResult(
            text=reply,
            memory_id=last_write[0] if last_write is not None else None,
            memory_action=last_write[1] if last_write is not None else None,
        )

    async def history(self, *, user_id: int) -> list[Message]:
        async with self.db.session() as repos:
            conversation = await repos.conversations.find_user(user_id)
            if conversation is None:
                return []
            return await repos.messages.get_all(conversation.id)

    async def clear(self, *, user_id: int) -> int:
        async with self.db.session() as repos:
            conversation = await repos.conversations.find_user(user_id)
            if conversation is None:
                return 0
            return await repos.messages.delete_all(conversation.id)

    async def delete_last(self, *, user_id: int) -> bool:
        async with self.db.session() as repos:
            conversation = await repos.conversations.find_user(user_id)
            if conversation is None:
                return False
            return await repos.messages.delete_last(conversation.id)

    async def export_data(self, *, user_id: int) -> dict[str, Any]:
        """Everything stored about the user, for the Data category export."""
        async with self.db.session() as repos:
            conversation = await repos.conversations.find_user(user_id)
            messages = await repos.messages.get_all(conversation.id) if conversation is not None else []
            guild_messages = await repos.messages.get_authored_in_guild(user_id)
            replies = await repos.messages.get_replies_to([message.id for message, _guild_id in guild_messages])
            memories = await repos.user_memory.list_for_user(user_id)

        replies_by_parent = {message.reply_to_id: message for message in replies if message.reply_to_id is not None}
        guild_pairs = [
            {
                "guild_id": guild_id,
                "message": {
                    "content": message.content,
                    "created_at": message.created_at.isoformat(),
                },
                "reply": (
                    {
                        "content": reply.content,
                        "created_at": reply.created_at.isoformat(),
                    }
                    if (reply := replies_by_parent.get(message.id)) is not None
                    else None
                ),
            }
            for message, guild_id in guild_messages
        ]

        return {
            "version": 1,
            "exported_at": datetime.now(UTC).isoformat(),
            "user_id": user_id,
            "conversation": [
                {"role": message.role.value, "content": message.content, "created_at": message.created_at.isoformat()}
                for message in messages
            ],
            "guild_messages": guild_pairs,
            "memories": [
                {
                    "id": memory.id,
                    "content": memory.content,
                    "source": memory.source.value,
                    "created_at": memory.created_at.isoformat(),
                    "updated_at": memory.updated_at.isoformat(),
                }
                for memory in memories
            ],
        }

    async def _resolve_conversation(self, repos: Repositories, context: ConversationContext) -> Conversation:
        await repos.users.touch(context.user_id)

        if context.scope is ConversationScope.USER:
            return await repos.conversations.get_or_create_user(context.user_id)

        if context.guild_id is None:
            raise ValueError("a guild conversation requires a guild_id")

        guild = await repos.guilds.find(context.guild_id)
        if guild is None or guild.left_at is not None:
            await repos.guilds.mark_joined(context.guild_id)
        return await repos.conversations.get_or_create_guild(context.guild_id)

    def _build_request(
        self,
        context: ConversationContext,
        messages: list[Message],
        memory_block: str,
        message: str,
        search_enabled: bool,
    ) -> LLMRequest:
        user_prompt_parts = [
            build_context_block(
                user_id=context.user_id,
                username=context.username,
                guild_name=context.guild_name,
                channel_name=context.channel_name,
            )
        ]
        if memory_block:
            user_prompt_parts.append(f"<memory>\n{memory_block}\n</memory>")
        user_prompt_parts.append(self._format_user_message(context, message))

        context_messages = [LLMContextMessage(role=item.role.value, content=item.content) for item in reversed(messages)]
        return LLMRequest(
            system_prompt=get_system_prompt(
                self.settings.llm.persona_prompt_path,
                reload=self.settings.llm.reload_prompts,
            ),
            user_prompt="\n\n".join(user_prompt_parts),
            context_messages=context_messages or None,
            search_enabled=search_enabled,
        )

    @staticmethod
    def _format_user_message(context: ConversationContext, message: str) -> str:
        if context.scope is ConversationScope.USER:
            return message
        return (
            f"{context.display_name} (ID: {context.user_id}, username: {context.username}) "
            f"in channel {context.channel_name} said:\n" + message
        )
