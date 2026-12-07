from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Column, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.chat.conversation import Conversation, ConversationScope, conversation_table
from songbird.db.models.chat.exceptions import ConversationNotFoundError
from songbird.utils.id_factory import make_id


@dataclass
class ConversationRepository:
    session: AsyncSession

    async def find(self, conversation_id: UUID) -> Conversation | None:
        stmt = select(conversation_table).where(conversation_table.c.id == conversation_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return Conversation.model_validate(row) if row is not None else None

    async def find_user(self, user_id: int) -> Conversation | None:
        return await self._find(ConversationScope.USER, conversation_table.c.user_id, user_id)

    async def find_guild(self, guild_id: int) -> Conversation | None:
        return await self._find(ConversationScope.GUILD, conversation_table.c.guild_id, guild_id)

    async def get_or_create_user(self, user_id: int) -> Conversation:
        """Return the user's shared DM and /chat conversation, creating it if needed.

        The caller must have inserted the ``bot_user`` row first, because the FK requires it.
        """
        return await self._get_or_create(ConversationScope.USER, conversation_table.c.user_id, user_id)

    async def get_or_create_guild(self, guild_id: int) -> Conversation:
        """Return the guild conversation, creating it if needed.

        The caller must have inserted the ``guild`` row first, because the FK requires it.
        """
        return await self._get_or_create(ConversationScope.GUILD, conversation_table.c.guild_id, guild_id)

    async def delete(self, conversation_id: UUID) -> bool:
        stmt = delete(conversation_table).where(conversation_table.c.id == conversation_id).returning(conversation_table.c.id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def delete_for_user(self, user_id: int) -> bool:
        stmt = (
            delete(conversation_table)
            .where(conversation_table.c.user_id == user_id, conversation_table.c.scope == ConversationScope.USER.value)
            .returning(conversation_table.c.id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def delete_for_guild(self, guild_id: int) -> bool:
        stmt = (
            delete(conversation_table)
            .where(conversation_table.c.guild_id == guild_id, conversation_table.c.scope == ConversationScope.GUILD.value)
            .returning(conversation_table.c.id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def _find(self, scope: ConversationScope, owner_column: Column[int], owner_id: int) -> Conversation | None:
        stmt = select(conversation_table).where(
            conversation_table.c.scope == scope.value,
            owner_column == owner_id,
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return Conversation.model_validate(row) if row is not None else None

    async def _get_or_create(self, scope: ConversationScope, owner_column: Column[int], owner_id: int) -> Conversation:
        """Find or create a conversation under default READ COMMITTED isolation.

        The conflict fallback reads the row that won the race, which READ COMMITTED makes
        visible. Under REPEATABLE READ or SERIALIZABLE, retry in a fresh transaction instead.
        """
        existing = await self._find(scope, owner_column, owner_id)
        if existing is not None:
            return existing

        stmt = (
            pg_insert(conversation_table)
            .values(
                {
                    conversation_table.c.id: make_id(),
                    conversation_table.c.scope: scope.value,
                    owner_column: owner_id,
                }
            )
            .on_conflict_do_nothing(index_elements=[owner_column], index_where=conversation_table.c.scope == scope.value)
            .returning(conversation_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is not None:
            return Conversation.model_validate(row)

        # Another writer created the row between the select and the insert.
        existing = await self._find(scope, owner_column, owner_id)
        if existing is None:
            raise ConversationNotFoundError(data={"scope": scope.value, "owner_id": owner_id})
        return existing
