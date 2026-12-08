"""Integration tests for bans, blackwall, audit, and cascade behavior."""

import asyncio

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.chat.message import CreateMessage, MessageRole
from songbird.db.models.chat.user_memory import CreateUserMemory
from songbird.db.models.management.audit_log import (
    BLACKWALL_TRIGGER_ACTIONS,
    AuditLogAction,
    CreateAuditLog,
    audit_log_table,
)
from songbird.db.models.management.blackwall import BlackwallPunishment, CreateBlackwall, UpdateBlackwall
from songbird.db.models.management.bot_settings import BotStatus, UpdateBotSettings
from songbird.db.models.management.exceptions import (
    BlackwallAlreadyExistsError,
    BlackwallNotFoundError,
    GuildBanAlreadyExistsError,
    UserBanAlreadyExistsError,
)
from songbird.db.repositories.chat.conversation import ConversationRepository
from songbird.db.repositories.chat.message import MessageRepository
from songbird.db.repositories.chat.user_memory import UserMemoryRepository
from songbird.db.repositories.feedback.thread import FeedbackThreadRepository
from songbird.db.repositories.management.audit_log import AuditLogRepository
from songbird.db.repositories.management.blackwall import BlackwallRepository
from songbird.db.repositories.management.bot_settings import BotSettingsRepository
from songbird.db.repositories.management.guild_ban import GuildBanRepository
from songbird.db.repositories.management.user_ban import UserBanRepository
from songbird.db.repositories.registry.bot_user import BotUserRepository
from songbird.db.repositories.registry.guild import GuildRepository
from songbird.db.repositories.registry.user_settings import UserSettingsRepository

pytestmark = pytest.mark.db


async def _setup(session: AsyncSession, *, guild_id: int = 1, user_id: int = 1) -> None:
    await GuildRepository(session).mark_joined(guild_id)
    await BotUserRepository(session).ensure(user_id)
    await session.commit()


async def test_duplicate_user_ban_keeps_the_transaction_usable(public_session: AsyncSession) -> None:
    repo = UserBanRepository(public_session)
    assert (await repo.create_ban(1, "spam")).user_id == 1
    await public_session.commit()

    with pytest.raises(UserBanAlreadyExistsError):
        await repo.create_ban(1, "again")

    assert (await public_session.execute(text("SELECT 1"))).scalar_one() == 1
    assert await repo.is_banned(1) is True
    assert [ban.user_id for ban in await repo.list_bans()] == [1]
    assert await repo.delete_ban(1) is True
    await public_session.commit()
    assert await repo.delete_ban(1) is False


async def test_duplicate_guild_ban_keeps_the_transaction_usable(public_session: AsyncSession) -> None:
    repo = GuildBanRepository(public_session)
    await repo.create_ban(1, "raid")
    await public_session.commit()

    with pytest.raises(GuildBanAlreadyExistsError):
        await repo.create_ban(1, "again")

    assert (await public_session.execute(text("SELECT 1"))).scalar_one() == 1
    assert await repo.is_banned(1) is True
    assert await repo.delete_ban(1) is True
    await public_session.commit()
    assert await repo.delete_ban(1) is False


async def test_bot_settings_ensure_and_update(public_session: AsyncSession) -> None:
    repo = BotSettingsRepository(public_session)

    created = await repo.ensure("online", "Hello")
    await public_session.commit()
    assert created.status is BotStatus.ONLINE
    assert created.activity == "Hello"

    await asyncio.sleep(0.01)
    ensured = await repo.ensure("dnd", "Ignored")
    await public_session.commit()
    assert ensured.status is BotStatus.ONLINE
    assert ensured.activity == "Hello"
    assert ensured.updated_at == created.updated_at

    updated = await repo.update(UpdateBotSettings(status=BotStatus.IDLE, activity="New"))
    await public_session.commit()
    assert updated.status is BotStatus.IDLE
    assert updated.activity == "New"
    assert updated.updated_at > created.updated_at


async def test_bot_settings_update_creates_the_row(public_session: AsyncSession) -> None:
    updated = await BotSettingsRepository(public_session).update(UpdateBotSettings(activity="Only text"))
    await public_session.commit()

    assert updated.status is BotStatus.ONLINE
    assert updated.activity == "Only text"


async def test_bot_settings_update_can_clear_activity(public_session: AsyncSession) -> None:
    repo = BotSettingsRepository(public_session)
    await repo.ensure("online", "Hello")
    await public_session.commit()

    cleared = await repo.update(UpdateBotSettings(activity=None))
    await public_session.commit()

    assert cleared.activity is None


async def test_blackwall_create_duplicate_and_update(public_session: AsyncSession) -> None:
    await _setup(public_session)
    repo = BlackwallRepository(public_session)

    created = await repo.create(CreateBlackwall(guild_id=1))
    await public_session.commit()

    assert created.channel_id is None
    assert created.whitelisted_roles == []
    assert created.punishment is BlackwallPunishment.BAN

    with pytest.raises(BlackwallAlreadyExistsError):
        await repo.create(CreateBlackwall(guild_id=1))

    assert (await public_session.execute(text("SELECT 1"))).scalar_one() == 1
    await public_session.commit()

    updated = await repo.update(
        1,
        UpdateBlackwall(channel_id=10, whitelisted_roles=(1, 2), punishment=BlackwallPunishment.KICK),
    )
    await public_session.commit()

    assert updated.channel_id == 10
    assert updated.whitelisted_roles == [1, 2]
    assert updated.punishment is BlackwallPunishment.KICK


async def test_blackwall_update_requires_a_field(public_session: AsyncSession) -> None:
    await _setup(public_session)
    await BlackwallRepository(public_session).create(CreateBlackwall(guild_id=1))
    await public_session.commit()

    with pytest.raises(ValueError, match="at least one field"):
        await BlackwallRepository(public_session).update(1, UpdateBlackwall())


async def test_blackwall_update_missing_row_raises_not_found(public_session: AsyncSession) -> None:
    with pytest.raises(BlackwallNotFoundError):
        await BlackwallRepository(public_session).update(404, UpdateBlackwall(channel_id=10))


async def test_blackwall_create_requires_guild(public_session: AsyncSession) -> None:
    with pytest.raises(IntegrityError):
        await BlackwallRepository(public_session).create(CreateBlackwall(guild_id=404))
    await public_session.rollback()


async def test_audit_counting_and_global_rows(public_session: AsyncSession) -> None:
    await _setup(public_session)
    repo = AuditLogRepository(public_session)

    await repo.create(CreateAuditLog(action=AuditLogAction.USER_BAN, target_id=1, metadata={"reason": "spam"}))
    await repo.create(CreateAuditLog(action=AuditLogAction.BLACKWALL_WARN, guild_id=1, target_id=1))
    await repo.create(CreateAuditLog(action=AuditLogAction.BLACKWALL_KICK, guild_id=1, target_id=1))
    await repo.create(CreateAuditLog(action=AuditLogAction.BLACKWALL_BAN, guild_id=1, target_id=1))
    await public_session.commit()

    rows = (await public_session.execute(select(audit_log_table))).mappings().all()
    assert {row["action"] for row in rows} == {
        AuditLogAction.USER_BAN,
        AuditLogAction.BLACKWALL_WARN,
        AuditLogAction.BLACKWALL_KICK,
        AuditLogAction.BLACKWALL_BAN,
    }
    assert next(row for row in rows if row["action"] == AuditLogAction.USER_BAN)["metadata"] == {"reason": "spam"}
    assert await repo.count(1, BLACKWALL_TRIGGER_ACTIONS) == 3


async def test_user_erasure_cascades_but_ban_survives(public_session: AsyncSession) -> None:
    await _setup(public_session, user_id=1)
    await BotUserRepository(public_session).ensure(2)
    await public_session.commit()

    dm = await ConversationRepository(public_session).get_or_create_user(1)
    guild_conversation = await ConversationRepository(public_session).get_or_create_guild(1)
    await public_session.commit()

    await UserSettingsRepository(public_session).ensure(1)
    await UserMemoryRepository(public_session).create(CreateUserMemory(user_id=1, content="memory"))
    await FeedbackThreadRepository(public_session).upsert(1, 100)
    await MessageRepository(public_session).create(
        CreateMessage(conversation_id=dm.id, role=MessageRole.USER, content="dm", author_id=1)
    )
    await MessageRepository(public_session).create(
        CreateMessage(conversation_id=guild_conversation.id, role=MessageRole.USER, content="mine", author_id=1)
    )
    await MessageRepository(public_session).create(
        CreateMessage(conversation_id=guild_conversation.id, role=MessageRole.USER, content="theirs", author_id=2)
    )
    await UserBanRepository(public_session).create_ban(1, "erasure test")
    await public_session.commit()

    assert await BotUserRepository(public_session).delete(1) is True
    await public_session.commit()

    assert await BotUserRepository(public_session).find(1) is None
    assert await UserSettingsRepository(public_session).find(1) is None
    assert await UserMemoryRepository(public_session).count(1) == 0
    assert await FeedbackThreadRepository(public_session).find(1) is None
    assert await ConversationRepository(public_session).find_user(1) is None
    assert await UserBanRepository(public_session).is_banned(1) is True

    rows = await public_session.execute(text("SELECT content FROM message ORDER BY id"))
    assert [row[0] for row in rows] == ["theirs"]
    assert await ConversationRepository(public_session).find_guild(1) is not None


async def test_guild_ban_deletes_conversation_but_keeps_registry(public_session: AsyncSession) -> None:
    await _setup(public_session)
    guild_conversation = await ConversationRepository(public_session).get_or_create_guild(1)
    await MessageRepository(public_session).create(
        CreateMessage(conversation_id=guild_conversation.id, role=MessageRole.MODEL, content="hi")
    )
    await public_session.commit()

    await GuildBanRepository(public_session).create_ban(1, "raid")
    assert await ConversationRepository(public_session).delete_for_guild(1) is True
    await public_session.commit()

    assert await GuildRepository(public_session).find(1) is not None
    assert await GuildBanRepository(public_session).is_banned(1) is True
    assert await ConversationRepository(public_session).find_guild(1) is None
