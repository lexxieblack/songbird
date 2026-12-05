"""Offline tests for the conversation, message, and user-memory models."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import CheckConstraint, Table

from songbird.db.models.chat.conversation import Conversation, ConversationScope, conversation_table
from songbird.db.models.chat.exceptions import ConversationNotFoundError
from songbird.db.models.chat.message import CreateMessage, Message, MessageRole, message_table
from songbird.db.models.chat.user_profile import UserProfile, user_profile_table

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def _check_names(table: Table) -> set[str]:
    return {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint) and isinstance(constraint.name, str)
    }


def test_conversation_table_shape() -> None:
    assert set(conversation_table.columns.keys()) == {"id", "scope", "user_id", "guild_id", "created_at"}
    assert list(conversation_table.primary_key.columns.keys()) == ["id"]
    assert conversation_table.c.user_id.nullable is True
    assert conversation_table.c.guild_id.nullable is True
    assert _check_names(conversation_table) == {"conversation_scope_check", "conversation_owner_check"}

    indexes = {str(index.name): index for index in conversation_table.indexes}
    assert set(indexes) == {"conversation_dm_key_idx", "conversation_guild_key_idx"}
    assert indexes["conversation_dm_key_idx"].unique is True
    assert indexes["conversation_guild_key_idx"].unique is True


def test_message_table_shape() -> None:
    assert set(message_table.columns.keys()) == {
        "id",
        "conversation_id",
        "author_id",
        "role",
        "content",
        "created_at",
    }
    assert list(message_table.primary_key.columns.keys()) == ["id"]
    assert message_table.c.author_id.nullable is True
    assert _check_names(message_table) == {"message_author_check", "message_content_check", "message_role_check"}

    indexes = {index.name for index in message_table.indexes}
    assert indexes == {"message_author_idx", "message_conversation_idx"}

    conversation_fk = next(iter(message_table.c.conversation_id.foreign_keys))
    author_fk = next(iter(message_table.c.author_id.foreign_keys))
    assert conversation_fk.target_fullname == "conversation.id"
    assert conversation_fk.ondelete == "CASCADE"
    assert author_fk.target_fullname == "bot_user.user_id"
    assert author_fk.ondelete == "CASCADE"


def test_user_profile_cascades_from_bot_user() -> None:
    assert set(user_profile_table.columns.keys()) == {"user_id", "memory", "created_at", "updated_at"}

    foreign_key = next(iter(user_profile_table.c.user_id.foreign_keys))
    assert foreign_key.target_fullname == "bot_user.user_id"
    assert foreign_key.ondelete == "CASCADE"


def test_conversation_requires_exactly_one_owner() -> None:
    dm = Conversation(
        id=uuid4(),
        scope=ConversationScope.DM,
        user_id=1,
        guild_id=None,
        created_at=NOW,
    )
    guild = Conversation(
        id=uuid4(),
        scope=ConversationScope.GUILD,
        user_id=None,
        guild_id=2,
        created_at=NOW,
    )

    assert dm.scope is ConversationScope.DM
    assert guild.scope is ConversationScope.GUILD

    with pytest.raises(ValidationError):
        Conversation(id=uuid4(), scope=ConversationScope.DM, user_id=None, guild_id=2, created_at=NOW)
    with pytest.raises(ValidationError):
        Conversation(id=uuid4(), scope=ConversationScope.GUILD, user_id=1, guild_id=2, created_at=NOW)


def test_create_message_enforces_role_and_author() -> None:
    conversation_id = uuid4()

    user_message = CreateMessage(
        conversation_id=conversation_id,
        role=MessageRole.USER,
        content="hello",
        author_id=1,
    )
    model_message = CreateMessage(conversation_id=conversation_id, role=MessageRole.MODEL, content="hi")

    assert user_message.author_id == 1
    assert model_message.author_id is None

    with pytest.raises(ValidationError):
        CreateMessage(conversation_id=conversation_id, role=MessageRole.USER, content="hello")
    with pytest.raises(ValidationError):
        CreateMessage(conversation_id=conversation_id, role=MessageRole.MODEL, content="hi", author_id=1)
    with pytest.raises(ValidationError):
        CreateMessage(conversation_id=conversation_id, role=MessageRole.USER, content="", author_id=1)


def test_create_message_is_frozen() -> None:
    message = CreateMessage(conversation_id=uuid4(), role=MessageRole.MODEL, content="hi")

    with pytest.raises(ValidationError):
        message.content = "changed"


def test_message_and_profile_read_legacy_null_author_and_memory() -> None:
    message = Message.model_validate(
        {
            "id": uuid4(),
            "conversation_id": uuid4(),
            "author_id": None,
            "role": "user",
            "content": "legacy",
            "created_at": NOW,
        }
    )
    profile = UserProfile.model_validate({"user_id": 1, "memory": None, "created_at": NOW, "updated_at": NOW})

    assert message.role is MessageRole.USER
    assert message.author_id is None
    assert profile.memory is None


def test_chat_exceptions_have_default_messages() -> None:
    assert str(ConversationNotFoundError()) == "Conversation not found"
