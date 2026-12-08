"""Integration tests for conversation and message repositories."""

import asyncio
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from songbird.db.models.chat.message import CreateMessage, MessageRole
from songbird.db.repositories.chat.conversation import ConversationRepository
from songbird.db.repositories.chat.message import MessageRepository
from songbird.db.repositories.registry.bot_user import BotUserRepository
from songbird.db.repositories.registry.guild import GuildRepository

pytestmark = pytest.mark.db


async def _setup(session: AsyncSession, *, user_id: int = 1, guild_id: int = 1) -> None:
    await GuildRepository(session).mark_joined(guild_id)
    await BotUserRepository(session).ensure(user_id)
    await session.commit()


async def test_get_or_create_is_idempotent(public_session: AsyncSession) -> None:
    await _setup(public_session)

    repo = ConversationRepository(public_session)
    dm = await repo.get_or_create_user(1)
    guild = await repo.get_or_create_guild(1)
    await public_session.commit()

    assert (await repo.get_or_create_user(1)).id == dm.id
    assert (await repo.get_or_create_guild(1)).id == guild.id
    assert dm.user_id == 1
    assert dm.guild_id is None
    assert guild.guild_id == 1
    assert guild.user_id is None


async def test_concurrent_get_or_create_user_returns_one_row(public_engine: AsyncEngine, public_session: AsyncSession) -> None:
    await BotUserRepository(public_session).ensure(1)
    await public_session.commit()

    async def create() -> UUID:
        async with async_sessionmaker(public_engine, expire_on_commit=False)() as session:
            conversation = await ConversationRepository(session).get_or_create_user(1)
            await session.commit()
            return conversation.id

    first, second = await asyncio.gather(create(), create())

    assert first == second


async def test_conversation_deletes(public_session: AsyncSession) -> None:
    await _setup(public_session)

    repo = ConversationRepository(public_session)
    dm = await repo.get_or_create_user(1)
    guild = await repo.get_or_create_guild(1)
    await public_session.commit()

    assert await repo.delete_for_user(1) is True
    await public_session.commit()
    assert await repo.find(dm.id) is None
    assert await repo.find(guild.id) is not None

    assert await repo.delete_for_guild(1) is True
    await public_session.commit()
    assert await repo.find(guild.id) is None


async def test_message_history_and_limits(public_session: AsyncSession) -> None:
    await _setup(public_session)
    dm = await ConversationRepository(public_session).get_or_create_user(1)
    await public_session.commit()

    repo = MessageRepository(public_session)
    expected: list[str] = []
    for i in range(5):
        user_content = f"u{i}"
        model_content = f"m{i}"
        await repo.create(CreateMessage(conversation_id=dm.id, role=MessageRole.USER, content=user_content, author_id=1))
        await repo.create(CreateMessage(conversation_id=dm.id, role=MessageRole.MODEL, content=model_content))
        expected.extend((user_content, model_content))
    await public_session.commit()

    assert [message.content for message in await repo.get_all(dm.id)] == expected
    assert [message.content for message in await repo.get_newest(dm.id, limit=3)] == ["m4", "u4", "m3"]
    assert await repo.count(dm.id) == 10


async def test_trim_boundaries(public_session: AsyncSession) -> None:
    await _setup(public_session)
    dm = await ConversationRepository(public_session).get_or_create_user(1)

    repo = MessageRepository(public_session)
    for i in range(10):
        await repo.create(CreateMessage(conversation_id=dm.id, role=MessageRole.MODEL, content=f"m{i}"))
    await public_session.commit()

    assert await repo.trim(dm.id, 20) == 0
    assert await repo.trim(dm.id, 10) == 0
    assert await repo.trim(dm.id, 6) == 4
    await public_session.commit()

    assert [message.content for message in await repo.get_all(dm.id)] == [f"m{i}" for i in range(4, 10)]


async def test_delete_last_and_delete_all(public_session: AsyncSession) -> None:
    await _setup(public_session)
    dm = await ConversationRepository(public_session).get_or_create_user(1)

    repo = MessageRepository(public_session)
    assert await repo.delete_last(dm.id) is False

    for i in range(3):
        await repo.create(CreateMessage(conversation_id=dm.id, role=MessageRole.MODEL, content=f"m{i}"))
    await public_session.commit()

    assert await repo.delete_last(dm.id) is True
    await public_session.commit()
    assert [message.content for message in await repo.get_all(dm.id)] == ["m0", "m1"]
    assert await repo.delete_all(dm.id) == 2
    await public_session.commit()
    assert await repo.count(dm.id) == 0


async def test_delete_last_removes_the_user_turn_with_its_reply(public_session: AsyncSession) -> None:
    await _setup(public_session)
    dm = await ConversationRepository(public_session).get_or_create_user(1)
    repo = MessageRepository(public_session)

    user_message = await repo.create(CreateMessage(conversation_id=dm.id, role=MessageRole.USER, content="hi", author_id=1))
    await repo.create(CreateMessage(conversation_id=dm.id, role=MessageRole.MODEL, content="hello", reply_to_id=user_message.id))
    await public_session.commit()

    assert await repo.delete_last(dm.id) is True
    await public_session.commit()
    assert await repo.get_all(dm.id) == []
