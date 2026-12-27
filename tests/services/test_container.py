from types import SimpleNamespace
from typing import Any, cast

import pytest

from songbird.config import Settings
from songbird.db.models.chat.message import CreateMessage, MessageRole
from songbird.db.session import Database
from songbird.services.attachments import AttachmentLoader
from songbird.services.blackwall import BlackwallService
from songbird.services.bot_settings import BotSettingsService
from songbird.services.chat import ChatService
from songbird.services.container import close_container, create_container
from songbird.services.currency import CurrencyService
from songbird.services.feedback import FeedbackService
from songbird.services.games.daily import DailyService
from songbird.services.games.game import GameService
from songbird.services.games.leaderboard import LeaderboardService
from songbird.services.games.wallet import WalletService
from songbird.services.gif import GifService
from songbird.services.guilds import GuildService
from songbird.services.image_translation import ImageTranslationService
from songbird.services.link_fixer import LinkFixerService
from songbird.services.llm import LLMService
from songbird.services.management import ManagementService
from songbird.services.member_roles import MemberRolesService
from songbird.services.memory import MemoryService
from songbird.services.translation import TranslationService
from songbird.services.user_settings import UserSettingsService
from songbird.services.wolfram import WolframService


async def test_create_container_wires_every_service(settings: Settings, fake_genai_client: SimpleNamespace) -> None:  # noqa: ARG001
    container = await create_container(settings)
    try:
        assert container.settings is settings
        assert isinstance(container.db, Database)
        assert isinstance(container.llm, LLMService)
        assert isinstance(container.translation, TranslationService)
        assert isinstance(container.image_translation, ImageTranslationService)
        assert isinstance(container.link_fixer, LinkFixerService)
        assert isinstance(container.wolfram, WolframService)
        assert isinstance(container.currency, CurrencyService)
        assert isinstance(container.gif, GifService)
        assert isinstance(container.chat, ChatService)
        assert isinstance(container.attachments, AttachmentLoader)
        assert container.chat.attachments is container.attachments
        assert isinstance(container.guilds, GuildService)
        assert isinstance(container.user_settings, UserSettingsService)
        assert isinstance(container.memory, MemoryService)
        assert isinstance(container.member_roles, MemberRolesService)
        assert set(container.game.kinds()) == {
            "battleship",
            "blackjack",
            "connect4",
            "deathroll",
            "deathroll_free",
            "hangman",
            "portau",
            "portau_solo",
            "tictactoe",
            "tictactoe_solo",
        }
        assert isinstance(container.game, GameService)
        assert isinstance(container.wallet, WalletService)
        assert isinstance(container.leaderboard, LeaderboardService)
        assert isinstance(container.daily, DailyService)
        assert isinstance(container.management, ManagementService)
        assert isinstance(container.blackwall, BlackwallService)
        assert isinstance(container.bot_settings, BotSettingsService)
        assert isinstance(container.feedback, FeedbackService)
        assert container.chat.db is container.db
        assert container.game.db is container.db
        assert container.game.wallet is container.wallet
        assert container.daily.db is container.db
        assert container.daily.wallet is container.wallet
        assert container.management.db is container.db
        assert container.management.games is container.game
        assert container.member_roles.db is container.db
        assert container.blackwall.db is container.db
        assert container.bot_settings.db is container.db
    finally:
        await close_container(container)


class _Engine:
    def __init__(self) -> None:
        self.disposed = False

    async def dispose(self) -> None:
        self.disposed = True


class _Client:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


async def test_close_container_releases_clients(settings: Settings, fake_genai_client: SimpleNamespace) -> None:  # noqa: ARG001
    container = await create_container(settings)
    await container.db.engine.dispose()
    engine = _Engine()
    container.db.engine = cast(Any, engine)
    llm_client = _Client()
    container.llm._client = cast(Any, llm_client)

    await close_container(container)

    assert container.link_fixer._client.is_closed
    assert container.translation._client.is_closed
    assert container.image_translation._client.is_closed
    assert container.currency._client.is_closed
    assert container.wolfram._client.is_closed
    assert llm_client.closed is True
    assert engine.disposed is True


async def test_close_container_swallows_cleanup_errors(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    fake_genai_client: SimpleNamespace,  # noqa: ARG001
) -> None:
    container = await create_container(settings)
    await container.db.engine.dispose()
    engine = _Engine()
    container.db.engine = cast(Any, engine)

    async def broken() -> None:
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(container.translation, "close", broken)

    await close_container(container)

    assert engine.disposed is True


@pytest.mark.db
async def test_database_session_commits_and_rolls_back(db: Database) -> None:
    async with db.session() as repos:
        await repos.users.ensure(5)
        conversation = await repos.conversations.get_or_create_user(5)
        await repos.messages.create(
            CreateMessage(conversation_id=conversation.id, role=MessageRole.USER, content="kept", author_id=5)
        )

    async with db.session() as repos:
        found = await repos.conversations.find_user(5)
        assert found is not None
        conversation = found
        assert [message.content for message in await repos.messages.get_all(conversation.id)] == ["kept"]

    with pytest.raises(RuntimeError, match="boom"):
        async with db.session() as repos:
            await repos.messages.create(CreateMessage(conversation_id=conversation.id, role=MessageRole.MODEL, content="discarded"))
            raise RuntimeError("boom")

    async with db.session() as repos:
        assert [message.content for message in await repos.messages.get_all(conversation.id)] == ["kept"]
