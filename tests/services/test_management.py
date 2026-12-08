"""Integration tests for owner-level management."""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.chat.message import CreateMessage, MessageRole
from songbird.db.models.chat.user_memory import CreateUserMemory
from songbird.db.models.management.audit_log import AuditLogAction
from songbird.db.models.management.exceptions import GuildBanAlreadyExistsError, UserBanAlreadyExistsError
from songbird.db.repositories.chat.conversation import ConversationRepository
from songbird.db.repositories.chat.message import MessageRepository
from songbird.db.repositories.chat.user_memory import UserMemoryRepository
from songbird.db.repositories.feedback.thread import FeedbackThreadRepository
from songbird.db.repositories.management.guild_ban import GuildBanRepository
from songbird.db.repositories.management.user_ban import UserBanRepository
from songbird.db.repositories.registry.bot_user import BotUserRepository
from songbird.db.repositories.registry.guild import GuildRepository
from songbird.db.repositories.registry.guild_member_roles import GuildMemberRolesRepository
from songbird.db.repositories.registry.user_settings import UserSettingsRepository
from songbird.db.session import Database
from songbird.services.management import ManagementService

pytestmark = pytest.mark.db


async def _seed(session: AsyncSession, *, guild_id: int = 1, user_id: int = 1) -> None:
    await GuildRepository(session).mark_joined(guild_id)
    await BotUserRepository(session).ensure(user_id)
    await session.commit()


async def test_ban_user_cascades_and_keeps_the_ban(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    await BotUserRepository(public_session).ensure(2)
    dm = await ConversationRepository(public_session).get_or_create_user(1)
    guild_conversation = await ConversationRepository(public_session).get_or_create_guild(1)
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
    await GuildMemberRolesRepository(public_session).record(1, 1, (5,))
    await public_session.commit()

    service = ManagementService(db)
    ban = await service.ban_user(actor_id=999, user_id=1, reason="spam")

    assert ban.user_id == 1
    async with db.session() as repos:
        assert await repos.users.find(1) is None
        assert await repos.user_settings.find(1) is None
        assert await repos.user_memory.count(1) == 0
        assert await repos.feedback.find(1) is None
        assert await repos.conversations.find_user(1) is None
        assert await repos.user_bans.is_banned(1) is True
        assert await repos.guild_member_roles.count_for_guild(1) == 0
        assert await repos.conversations.find_guild(1) is not None

    audit_rows = (await public_session.execute(text("SELECT action, actor_id FROM audit_log WHERE guild_id IS NULL"))).all()
    assert [tuple(row) for row in audit_rows] == [(AuditLogAction.USER_BAN.value, 999)]

    rows = await public_session.execute(text("SELECT content FROM message ORDER BY id"))
    assert [row[0] for row in rows] == ["theirs"]


async def test_duplicate_ban_raises(db: Database) -> None:
    service = ManagementService(db)
    await service.ban_user(actor_id=999, user_id=1)

    with pytest.raises(UserBanAlreadyExistsError):
        await service.ban_user(actor_id=999, user_id=1)


async def test_unban_user_returns_bool_and_audits(db: Database, public_session: AsyncSession) -> None:
    service = ManagementService(db)
    await service.ban_user(actor_id=999, user_id=1)

    assert await service.unban_user(actor_id=999, user_id=1) is True
    assert await service.unban_user(actor_id=999, user_id=1) is False

    rows = (await public_session.execute(text("SELECT action FROM audit_log WHERE guild_id IS NULL"))).all()
    assert {row[0] for row in rows} == {AuditLogAction.USER_BAN.value, AuditLogAction.USER_UNBAN.value}


async def test_ban_guild_deletes_the_conversation_but_keeps_the_guild(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    await ConversationRepository(public_session).get_or_create_guild(1)
    await public_session.commit()

    service = ManagementService(db)
    ban = await service.ban_guild(actor_id=999, guild_id=1, reason="raid")

    assert ban.guild_id == 1
    async with db.session() as repos:
        assert await repos.guilds.find(1) is not None
        assert await repos.conversations.find_guild(1) is None
        assert await repos.guild_bans.is_banned(1) is True

    audit_rows = (await public_session.execute(text("SELECT action FROM audit_log WHERE guild_id IS NULL"))).all()
    assert [row[0] for row in audit_rows] == [AuditLogAction.GUILD_BAN.value]

    assert await service.unban_guild(actor_id=999, guild_id=1) is True
    assert await service.unban_guild(actor_id=999, guild_id=1) is False


async def test_duplicate_guild_ban_raises(db: Database) -> None:
    service = ManagementService(db)
    await service.ban_guild(actor_id=999, guild_id=1)

    with pytest.raises(GuildBanAlreadyExistsError):
        await service.ban_guild(actor_id=999, guild_id=1)


async def test_erase_user_deletes_the_user_and_roles(db: Database, public_session: AsyncSession) -> None:
    await _seed(public_session)
    await GuildMemberRolesRepository(public_session).record(1, 1, (5,))
    await public_session.commit()
    service = ManagementService(db)

    assert await service.erase_user(1) is True

    async with db.session() as repos:
        assert await repos.users.find(1) is None
        assert await repos.guild_member_roles.count_for_guild(1) == 0

    assert await service.erase_user(1) is False


async def test_unban_clears_the_cached_ban(db: Database) -> None:
    service = ManagementService(db)
    await service.ban_user(actor_id=999, user_id=1)
    assert await service.is_user_banned(1) is True

    await service.unban_user(actor_id=999, user_id=1)
    assert await service.is_user_banned(1) is False

    await service.ban_guild(actor_id=999, guild_id=10)
    assert await service.is_guild_banned(10) is True

    await service.unban_guild(actor_id=999, guild_id=10)
    assert await service.is_guild_banned(10) is False


async def test_caches_and_lists(db: Database, public_session: AsyncSession) -> None:
    service = ManagementService(db)
    assert await service.is_user_banned(1) is False
    assert await service.is_guild_banned(1) is False

    await service.ban_user(actor_id=999, user_id=1)
    await service.ban_guild(actor_id=999, guild_id=10)

    assert await service.is_user_banned(1) is True
    assert await service.is_guild_banned(10) is True
    assert {ban.user_id for ban in await service.list_user_bans()} == {1}
    assert {ban.guild_id for ban in await service.list_guild_bans()} == {10}
    assert await service.banned_guild_ids() == {10}

    assert await UserBanRepository(public_session).is_banned(1) is True
    assert await GuildBanRepository(public_session).is_banned(10) is True
