"""Chat orchestration for the shared user conversation and guild conversations."""

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from structlog import BoundLogger

from songbird.config import Settings
from songbird.db.models.chat.conversation import Conversation, ConversationScope
from songbird.db.models.chat.exceptions import ChatSaveError, ChatUnavailableError, EmptyMessageError
from songbird.db.models.chat.message import CreateMessage, Message, MessageRole
from songbird.db.models.chat.message_file import CreateMessageFile, MessageFile
from songbird.db.session import Database, Repositories
from songbird.models.attachments import AttachmentBatch
from songbird.models.conversation import ChatResult, ConversationContext
from songbird.models.llm import LLMContextMessage, LLMRequest
from songbird.services.attachments import AttachmentLoader, Downloadable
from songbird.services.file_tools import FileToolset
from songbird.services.llm import CombinedToolset, LLMService
from songbird.services.memory import MemoryService
from songbird.services.memory_tools import MemoryToolset
from songbird.services.user_settings import UserSettingsService
from songbird.utils.logging import get_logger
from songbird.utils.prompts import build_context_block, get_system_prompt
from songbird.utils.text import strip_attachment_fences


class ChatService:
    def __init__(
        self,
        db: Database,
        llm: LLMService,
        settings: Settings,
        user_settings: UserSettingsService,
        memory: MemoryService,
        attachments: AttachmentLoader,
        logger: BoundLogger | None = None,
    ) -> None:
        self.db = db
        self.llm = llm
        self.settings = settings
        self.user_settings = user_settings
        self.memory = memory
        self.attachments = attachments
        self.logger = logger or get_logger(__name__)
        # ponytail: in-process only. A second bot process or worker would need a database lock.
        self._save_locks: dict[UUID, asyncio.Lock] = {}

    async def reply(
        self,
        *,
        context: ConversationContext,
        message: str,
        uploads: Sequence[Downloadable] = (),
    ) -> ChatResult:
        batch = await self.attachments.load(uploads)
        if (not message or not message.strip()) and batch.is_empty:
            raise EmptyMessageError()

        self.logger.info(
            "Chat started",
            user_id=context.user_id,
            username=context.username,
            guild_id=context.guild_id,
            scope=context.scope.value,
            source=context.source.value,
            text_attachments=len(batch.texts),
            images=len(batch.images),
            skipped_attachments=len(batch.skipped),
        )

        user_settings = await self.user_settings.get(context.user_id)
        memory_block = ""
        if context.scope is ConversationScope.USER and user_settings.memory_enabled:
            memory_block, _ = await self.memory.prompt_block(context.user_id)

        async with self.db.session() as repos:
            conversation = await self._resolve_conversation(repos, context)
            messages = await repos.messages.get_newest(conversation.id, self.settings.llm.message_count)
            files = await repos.message_files.list_for_messages([message.id for message in messages])
            search_enabled = user_settings.chat_search_enabled if context.scope is ConversationScope.USER else True
            request = self._build_request(context, messages, files, memory_block, message, batch, search_enabled)

        memory_toolset = (
            MemoryToolset(self.memory, context.user_id)
            if context.scope is ConversationScope.USER and user_settings.memory_enabled
            else None
        )
        file_toolset = (
            FileToolset(
                max_files=self.settings.llm.files_max_per_turn,
                max_chars=self.settings.llm.files_max_chars,
            )
            if self.settings.llm.files_enabled
            else None
        )
        toolsets = [toolset for toolset in (memory_toolset, file_toolset) if toolset is not None]
        combined = CombinedToolset(*toolsets) if len(toolsets) > 1 else (toolsets[0] if toolsets else None)

        try:
            result = await self.llm.call(request, toolset=combined)
        except Exception as e:
            raise ChatUnavailableError() from e

        outbound = file_toolset.attachments if file_toolset is not None else []
        reply = strip_attachment_fences(result.text, [attachment.content for attachment in outbound]).strip()
        if not reply and outbound:
            reply = f"Attached: {', '.join(attachment.filename for attachment in outbound)}"
        if not reply:
            self.logger.warning("Empty LLM response, skipping save", user_id=context.user_id, username=context.username)
            return ChatResult(text="")

        user_prompt = self._format_user_message(context, message)
        if batch.history_marker:
            user_prompt = f"{user_prompt}\n\n{batch.history_marker}"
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
                model_message = await repos.messages.create(
                    CreateMessage(
                        conversation_id=conversation.id,
                        role=MessageRole.MODEL,
                        content=reply,
                        reply_to_id=user_message.id,
                    )
                )
                if outbound:
                    await repos.message_files.create_many(
                        [
                            CreateMessageFile(
                                message_id=model_message.id,
                                filename=attachment.filename,
                                content=attachment.content,
                            )
                            for attachment in outbound
                        ]
                    )
                await repos.messages.trim(conversation.id, self.settings.db.retention_count)
        except Exception as e:
            raise ChatSaveError() from e

        last_write = memory_toolset.last_write if memory_toolset is not None else None
        self.logger.info(
            "Chat saved",
            user_id=context.user_id,
            username=context.username,
            guild_id=context.guild_id,
            scope=context.scope.value,
            memory_id=last_write[0] if last_write is not None else None,
            attachments=len(outbound),
            text_attachments=len(batch.texts),
            images=len(batch.images),
            skipped_attachments=len(batch.skipped),
        )
        return ChatResult(
            text=reply,
            attachments=outbound,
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
            conversation_files = await repos.message_files.list_for_messages([message.id for message in messages])
            reply_files = await repos.message_files.list_for_messages([reply.id for reply in replies])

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
                        "files": self._serialize_files(reply_files.get(reply.id, [])),
                    }
                    if (reply := replies_by_parent.get(message.id)) is not None
                    else None
                ),
            }
            for message, guild_id in guild_messages
        ]

        return {
            "version": 2,
            "exported_at": datetime.now(UTC).isoformat(),
            "user_id": user_id,
            "conversation": [
                {
                    "role": message.role.value,
                    "content": message.content,
                    "created_at": message.created_at.isoformat(),
                    "files": self._serialize_files(conversation_files.get(message.id, [])),
                }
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

    @staticmethod
    def _serialize_files(files: list[MessageFile]) -> list[dict[str, Any]]:
        return [{"filename": file.filename, "content": file.content, "size_bytes": file.size_bytes} for file in files]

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
        files: dict[UUID, list[MessageFile]],
        memory_block: str,
        message: str,
        batch: AttachmentBatch,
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
        prompt_block = batch.prompt_block()
        if prompt_block:
            user_prompt_parts.append(prompt_block)
        user_prompt_parts.append(self._format_user_message(context, message))

        context_messages = [
            LLMContextMessage(role=item.role.value, content=self._render_history_message(item, files.get(item.id, [])))
            for item in reversed(messages)
        ]
        return LLMRequest(
            system_prompt=get_system_prompt(
                self.settings.llm.persona_prompt_path,
                reload=self.settings.llm.reload_prompts,
            ),
            user_prompt="\n\n".join(user_prompt_parts),
            context_messages=context_messages or None,
            images=batch.inline_images,
            search_enabled=search_enabled,
        )

    def _render_history_message(self, message: Message, files: list[MessageFile]) -> str:
        if not files:
            return message.content

        limit = self.settings.llm.files_context_chars
        blocks = [message.content]
        for file in files:
            header = f"[attached file: {file.filename}, {len(file.content):,} chars]"
            if limit <= 0:
                blocks.append(header)
                continue
            preview = file.content[:limit]
            if len(file.content) > limit:
                preview += "\n[truncated]"
            blocks.append(f"{header}\n{preview}")
        return "\n\n".join(blocks)

    @staticmethod
    def _format_user_message(context: ConversationContext, message: str) -> str:
        if context.scope is ConversationScope.USER:
            return message
        return (
            f"{context.display_name} (ID: {context.user_id}, username: {context.username}) "
            f"in channel {context.channel_name} said:\n" + message
        )
