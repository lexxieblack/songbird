from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.chat.conversation import ConversationScope, conversation_table
from songbird.db.models.chat.message import CreateMessage, Message, message_table
from songbird.utils.id_factory import make_id


@dataclass
class MessageRepository:
    session: AsyncSession

    async def create(self, message: CreateMessage) -> Message:
        """Insert a message; the conversation and its author must already exist."""
        stmt = (
            insert(message_table)
            .values(
                id=make_id(),
                conversation_id=message.conversation_id,
                author_id=message.author_id,
                role=message.role.value,
                content=message.content,
                reply_to_id=message.reply_to_id,
            )
            .returning(message_table)
        )
        result = await self.session.execute(stmt)
        return Message.model_validate(result.mappings().one())

    async def get_newest(self, conversation_id: UUID, limit: int = 100) -> list[Message]:
        """Newest first, ordered by UUIDv7 id, which is chronological."""
        stmt = (
            select(message_table)
            .where(message_table.c.conversation_id == conversation_id)
            .order_by(message_table.c.id.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return [Message.model_validate(row) for row in result.mappings()]

    async def get_all(self, conversation_id: UUID, limit: int | None = None) -> list[Message]:
        stmt = select(message_table).where(message_table.c.conversation_id == conversation_id).order_by(message_table.c.id)
        if limit is not None:
            stmt = stmt.limit(limit)

        result = await self.session.execute(stmt)
        return [Message.model_validate(row) for row in result.mappings()]

    async def count(self, conversation_id: UUID) -> int:
        stmt = select(func.count()).select_from(message_table).where(message_table.c.conversation_id == conversation_id)
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def delete_all(self, conversation_id: UUID) -> int:
        stmt = delete(message_table).where(message_table.c.conversation_id == conversation_id)
        result = await self.session.execute(stmt)
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def delete_last(self, conversation_id: UUID) -> bool:
        """Delete the newest user turn and its reply, so history keeps alternating roles."""
        newest = (
            select(message_table.c.id, message_table.c.reply_to_id)
            .where(message_table.c.conversation_id == conversation_id)
            .order_by(message_table.c.id.desc())
            .limit(1)
        )
        row = (await self.session.execute(newest)).first()
        if row is None:
            return False

        ids = {row.id}
        if row.reply_to_id is not None:
            ids.add(row.reply_to_id)

        stmt = (
            delete(message_table)
            .where(
                message_table.c.conversation_id == conversation_id,
                message_table.c.id.in_(ids) | message_table.c.reply_to_id.in_(ids),
            )
            .returning(message_table.c.id)
        )
        result = await self.session.execute(stmt)
        return result.first() is not None

    async def trim(self, conversation_id: UUID, keep: int) -> int:
        """Keep the newest ``keep`` rows and delete the rest, in one statement."""
        if keep < 1:
            raise ValueError("keep must be at least 1")

        boundary = (
            select(message_table.c.id)
            .where(message_table.c.conversation_id == conversation_id)
            .order_by(message_table.c.id.desc())
            .offset(keep - 1)
            .limit(1)
            .scalar_subquery()
        )
        stmt = delete(message_table).where(
            message_table.c.conversation_id == conversation_id,
            message_table.c.id < boundary,
        )
        result = await self.session.execute(stmt)
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def get_authored_in_guild(self, user_id: int) -> list[tuple[Message, int]]:
        """The user's messages in guild conversations, paired with their guild id."""
        stmt = (
            select(message_table, conversation_table.c.guild_id)
            .join(conversation_table, message_table.c.conversation_id == conversation_table.c.id)
            .where(
                conversation_table.c.scope == ConversationScope.GUILD.value,
                message_table.c.author_id == user_id,
            )
            .order_by(message_table.c.id)
        )
        result = await self.session.execute(stmt)
        return [(Message.model_validate(row), int(row["guild_id"])) for row in result.mappings()]

    async def get_replies_to(self, message_ids: list[UUID]) -> list[Message]:
        if not message_ids:
            return []
        stmt = select(message_table).where(message_table.c.reply_to_id.in_(message_ids)).order_by(message_table.c.id)
        result = await self.session.execute(stmt)
        return [Message.model_validate(row) for row in result.mappings()]
