"""Database engine, session lifecycle, and repository wiring."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from songbird.config import DatabaseSettings
from songbird.db.repositories.chat.conversation import ConversationRepository
from songbird.db.repositories.chat.message import MessageRepository
from songbird.db.repositories.chat.message_file import MessageFileRepository
from songbird.db.repositories.chat.user_memory import UserMemoryRepository
from songbird.db.repositories.feedback.thread import FeedbackThreadRepository
from songbird.db.repositories.games.daily import DailyPlayRepository, DailyResultRepository
from songbird.db.repositories.games.game import GameRepository
from songbird.db.repositories.games.settings import GuildGamesSettingsRepository
from songbird.db.repositories.games.stats import GameStatsRepository
from songbird.db.repositories.games.wallet import WalletRepository
from songbird.db.repositories.management.audit_log import AuditLogRepository
from songbird.db.repositories.management.blackwall import BlackwallRepository
from songbird.db.repositories.management.bot_settings import BotSettingsRepository
from songbird.db.repositories.management.guild_ban import GuildBanRepository
from songbird.db.repositories.management.user_ban import UserBanRepository
from songbird.db.repositories.registry.bot_user import BotUserRepository
from songbird.db.repositories.registry.guild import GuildRepository
from songbird.db.repositories.registry.guild_member_roles import GuildMemberRolesRepository
from songbird.db.repositories.registry.guild_settings import GuildSettingsRepository
from songbird.db.repositories.registry.guild_settings_ai import GuildSettingsAIRepository
from songbird.db.repositories.registry.guild_settings_netwatch import GuildSettingsNetWatchRepository
from songbird.db.repositories.registry.guild_settings_roles import GuildSettingsRolesRepository
from songbird.db.repositories.registry.user_settings import UserSettingsRepository


@dataclass(frozen=True)
class Repositories:
    session: AsyncSession
    guilds: GuildRepository
    guild_member_roles: GuildMemberRolesRepository
    guild_settings: GuildSettingsRepository
    guild_settings_ai: GuildSettingsAIRepository
    guild_settings_netwatch: GuildSettingsNetWatchRepository
    guild_settings_roles: GuildSettingsRolesRepository
    users: BotUserRepository
    user_settings: UserSettingsRepository
    user_memory: UserMemoryRepository
    conversations: ConversationRepository
    messages: MessageRepository
    message_files: MessageFileRepository
    feedback: FeedbackThreadRepository
    user_bans: UserBanRepository
    guild_bans: GuildBanRepository
    blackwall: BlackwallRepository
    bot_settings: BotSettingsRepository
    audit: AuditLogRepository
    games: GameRepository
    game_stats: GameStatsRepository
    wallets: WalletRepository
    games_settings: GuildGamesSettingsRepository
    daily_results: DailyResultRepository
    daily_plays: DailyPlayRepository


def make_repositories(session: AsyncSession) -> Repositories:
    return Repositories(
        session=session,
        guilds=GuildRepository(session),
        guild_member_roles=GuildMemberRolesRepository(session),
        guild_settings=GuildSettingsRepository(session),
        guild_settings_ai=GuildSettingsAIRepository(session),
        guild_settings_netwatch=GuildSettingsNetWatchRepository(session),
        guild_settings_roles=GuildSettingsRolesRepository(session),
        users=BotUserRepository(session),
        user_settings=UserSettingsRepository(session),
        user_memory=UserMemoryRepository(session),
        conversations=ConversationRepository(session),
        messages=MessageRepository(session),
        message_files=MessageFileRepository(session),
        feedback=FeedbackThreadRepository(session),
        user_bans=UserBanRepository(session),
        guild_bans=GuildBanRepository(session),
        blackwall=BlackwallRepository(session),
        bot_settings=BotSettingsRepository(session),
        audit=AuditLogRepository(session),
        games=GameRepository(session),
        game_stats=GameStatsRepository(session),
        wallets=WalletRepository(session),
        games_settings=GuildGamesSettingsRepository(session),
        daily_results=DailyResultRepository(session),
        daily_plays=DailyPlayRepository(session),
    )


class Database:
    def __init__(self, settings: DatabaseSettings, engine: AsyncEngine | None = None) -> None:
        self.engine = engine or create_async_engine(
            settings.url,
            echo=settings.echo,
            pool_size=settings.pool_size,
            max_overflow=settings.max_overflow,
            pool_timeout=settings.pool_timeout,
            pool_recycle=settings.pool_recycle,
            pool_pre_ping=True,
        )
        self.session_factory = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
            autocommit=False,
        )

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[Repositories]:
        session = self.session_factory()
        try:
            yield make_repositories(session)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

    async def close(self) -> None:
        await self.engine.dispose()
