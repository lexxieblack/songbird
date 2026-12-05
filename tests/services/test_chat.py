"""Integration tests for the chat service."""

from typing import cast

import pytest

from songbird.config import Settings
from songbird.db.models.chat.exceptions import ChatUnavailableError, EmptyMessageError
from songbird.db.models.chat.message import MessageRole
from songbird.db.session import Database
from songbird.models.conversation import ConversationContext
from songbird.services.chat import ChatService
from songbird.services.llm import LLMService
from tests.support.llm import FakeLLMService

pytestmark = pytest.mark.db

DM_CONTEXT = ConversationContext(user_id=1, username="alice", display_name="Alice", channel_name="DM with alice")
GUILD_CONTEXT = ConversationContext(
    user_id=7,
    username="bob",
    display_name="Bobby",
    guild_id=10,
    guild_name="Test Guild",
    channel_name="general",
)


def _service(db: Database, llm: FakeLLMService, settings: Settings) -> ChatService:
    return ChatService(db, cast(LLMService, llm), settings)


async def test_dm_chat_saves_both_messages_with_authors(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("hello")
    service = _service(db, llm, settings)

    assert await service.reply(context=DM_CONTEXT, message="hi") == "hello"

    async with db.session() as repos:
        conversation = await repos.conversations.find_dm(1)
        assert conversation is not None
        messages = await repos.messages.get_all(conversation.id)
        assert await repos.users.find(1) is not None

    assert [(message.role, message.content, message.author_id) for message in messages] == [
        (MessageRole.USER, "hi", 1),
        (MessageRole.MODEL, "hello", None),
    ]


async def test_guild_chat_formats_the_author_into_the_user_message(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("hello bob")
    service = _service(db, llm, settings)

    assert await service.reply(context=GUILD_CONTEXT, message="hi") == "hello bob"

    async with db.session() as repos:
        conversation = await repos.conversations.find_guild(10)
        assert conversation is not None
        messages = await repos.messages.get_all(conversation.id)
        assert await repos.guilds.find(10) is not None

    assert messages[0].content == "Bobby (ID: 7, username: bob) in channel general said:\nhi"
    assert messages[0].author_id == 7


async def test_blank_message_is_rejected(db: Database, settings: Settings) -> None:
    llm = FakeLLMService()
    service = _service(db, llm, settings)

    with pytest.raises(EmptyMessageError):
        await service.reply(context=DM_CONTEXT, message="   ")
    assert llm.requests == []


async def test_llm_failure_raises_chat_unavailable(db: Database, settings: Settings) -> None:
    llm = FakeLLMService()
    llm.error = RuntimeError("upstream down")
    service = _service(db, llm, settings)

    with pytest.raises(ChatUnavailableError):
        await service.reply(context=DM_CONTEXT, message="hi")


async def test_empty_llm_response_saves_nothing(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("   ")
    service = _service(db, llm, settings)

    assert await service.reply(context=DM_CONTEXT, message="hi") == ""

    async with db.session() as repos:
        conversation = await repos.conversations.find_dm(1)
        assert conversation is not None
        assert await repos.messages.get_all(conversation.id) == []


async def test_retention_trims_the_conversation(db: Database, settings: Settings) -> None:
    settings.db.retention_count = 4
    llm = FakeLLMService("r1", "r2", "r3")
    service = _service(db, llm, settings)

    for message in ("m1", "m2", "m3"):
        await service.reply(context=DM_CONTEXT, message=message)

    async with db.session() as repos:
        conversation = await repos.conversations.find_dm(1)
        assert conversation is not None
        messages = await repos.messages.get_all(conversation.id)

    assert [message.content for message in messages] == ["m2", "r2", "m3", "r3"]


async def test_history_clear_and_delete_last(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("r1", "r2")
    service = _service(db, llm, settings)

    assert await service.history(user_id=1) == []
    await service.reply(context=DM_CONTEXT, message="m1")
    await service.reply(context=DM_CONTEXT, message="m2")

    assert [message.content for message in await service.history(user_id=1)] == ["m1", "r1", "m2", "r2"]
    assert await service.delete_last(user_id=1) is True
    assert [message.content for message in await service.history(user_id=1)] == ["m1", "r1", "m2"]
    assert await service.clear(user_id=1) == 3
    assert await service.history(user_id=1) == []


async def test_private_prompt_contains_profile_memory(db: Database, settings: Settings) -> None:
    async with db.session() as repos:
        await repos.users.ensure(1)
        await repos.profiles.upsert(1, "likes cats")
    llm = FakeLLMService("hello alice")
    service = _service(db, llm, settings)

    await service.reply(context=DM_CONTEXT, message="hi")

    request = llm.requests[0]
    assert "likes cats" in (request.system_prompt or "")
    assert request.context_messages is None


async def test_context_messages_are_oldest_first(db: Database, settings: Settings) -> None:
    async with db.session() as repos:
        await repos.users.ensure(1)
        conversation = await repos.conversations.get_or_create_dm(1)
        from songbird.db.models.chat.message import CreateMessage

        await repos.messages.create(
            CreateMessage(conversation_id=conversation.id, role=MessageRole.USER, content="one", author_id=1)
        )
        await repos.messages.create(CreateMessage(conversation_id=conversation.id, role=MessageRole.MODEL, content="two"))
    llm = FakeLLMService("reply")
    service = _service(db, llm, settings)

    await service.reply(context=DM_CONTEXT, message="three")

    context = llm.requests[0].context_messages
    assert context is not None
    assert [(message.role, message.content) for message in context] == [("user", "one"), ("model", "two")]
