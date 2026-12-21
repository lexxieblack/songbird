"""Application composition root."""

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from songbird.db.session import Database
from songbird.games.registry import build_registry, validate_registry
from songbird.games.words import load_word_lists
from songbird.services.attachments import AttachmentLoader
from songbird.services.blackwall import BlackwallService
from songbird.services.bot_settings import BotSettingsService
from songbird.services.chat import ChatService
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
from songbird.services.search import SearchService
from songbird.services.server_settings import ServerSettingsService
from songbird.services.translation import TranslationService
from songbird.services.user_settings import UserSettingsService
from songbird.services.wolfram import WolframService
from songbird.utils.logging import get_logger
from songbird.utils.prompts import validate_prompts

if TYPE_CHECKING:
    from songbird.config import Settings

logger = get_logger(__name__)


class Closeable(Protocol):
    async def close(self) -> None: ...


@dataclass
class ServiceContainer:
    settings: "Settings"
    db: Database
    llm: LLMService
    translation: TranslationService
    image_translation: ImageTranslationService
    link_fixer: LinkFixerService
    wolfram: WolframService
    search: SearchService
    currency: CurrencyService
    gif: GifService
    chat: ChatService
    attachments: AttachmentLoader
    guilds: GuildService
    user_settings: UserSettingsService
    memory: MemoryService
    member_roles: MemberRolesService
    server_settings: ServerSettingsService
    game: GameService
    wallet: WalletService
    leaderboard: LeaderboardService
    daily: DailyService
    management: ManagementService
    blackwall: BlackwallService
    bot_settings: BotSettingsService
    feedback: FeedbackService
    closeables: tuple[Closeable, ...]


async def create_container(settings: "Settings") -> ServiceContainer:
    """Create the engine, long-lived services, and their shared dependencies."""
    log = logger.bind(component="container")
    log.info("Creating service container")

    validate_prompts(
        [
            settings.llm.persona_prompt_path,
            settings.llm.summary_prompt_path,
            settings.llm.quickchat_prompt_path,
        ]
    )
    load_word_lists(settings.games.answer_list, settings.games.allowed_list)

    db = Database(settings.db)
    log.info("Database engine created", pool_size=settings.db.pool_size, max_overflow=settings.db.max_overflow)

    llm = LLMService(settings, logger=log.bind(service="llm"))
    translation = TranslationService(settings.translation, logger=log.bind(service="translation"))
    image_translation = ImageTranslationService(
        translation,
        settings.translation,
        logger=log.bind(service="image_translation"),
    )
    link_fixer = LinkFixerService(settings, logger=log.bind(service="link_fixer"))
    wolfram = WolframService(settings, logger=log.bind(service="wolfram"))
    search = SearchService(settings, logger=log.bind(service="search"))
    currency = CurrencyService(logger=log.bind(service="currency"))
    gif = GifService(settings.gif, logger=log.bind(service="gif"))

    user_settings = UserSettingsService(db, logger=log.bind(service="user_settings"))
    memory = MemoryService(db, logger=log.bind(service="memory"))
    attachments = AttachmentLoader(settings.llm, logger=log.bind(service="attachments"))
    chat = ChatService(
        db,
        llm,
        settings,
        user_settings,
        memory,
        attachments,
        logger=log.bind(service="chat"),
    )
    guilds = GuildService(db, logger=log.bind(service="guilds"))
    member_roles = MemberRolesService(db)
    server_settings = ServerSettingsService(db, logger=log.bind(service="server_settings"))

    registry = build_registry(settings.games)
    validate_registry(registry, settings.games.disabled_games)
    wallet = WalletService(db, settings.games, logger=log.bind(service="wallet"))
    leaderboard = LeaderboardService(db, logger=log.bind(service="leaderboard"))
    game = GameService(
        db,
        settings.games,
        registry,
        wallet,
        leaderboard,
        logger=log.bind(service="game"),
    )
    daily = DailyService(db, settings.games, wallet, logger=log.bind(service="daily"))

    management = ManagementService(db, games=game, logger=log.bind(service="management"))
    blackwall = BlackwallService(db, logger=log.bind(service="blackwall"))
    bot_settings = BotSettingsService(db, logger=log.bind(service="bot_settings"))
    feedback = FeedbackService(db, settings, logger=log.bind(service="feedback"))

    container = ServiceContainer(
        settings=settings,
        db=db,
        llm=llm,
        translation=translation,
        image_translation=image_translation,
        link_fixer=link_fixer,
        wolfram=wolfram,
        search=search,
        currency=currency,
        gif=gif,
        chat=chat,
        attachments=attachments,
        guilds=guilds,
        user_settings=user_settings,
        memory=memory,
        member_roles=member_roles,
        server_settings=server_settings,
        game=game,
        wallet=wallet,
        leaderboard=leaderboard,
        daily=daily,
        management=management,
        blackwall=blackwall,
        bot_settings=bot_settings,
        feedback=feedback,
        closeables=(db, llm, translation, image_translation, link_fixer, wolfram, search, currency),
    )

    log.info("Service container ready")
    return container


async def close_container(container: ServiceContainer) -> None:
    """Close every owned resource, logging failures without masking shutdown."""
    log = logger.bind(component="container")
    log.info("Closing service container")

    results = await asyncio.gather(*(service.close() for service in container.closeables), return_exceptions=True)
    for service, result in zip(container.closeables, results, strict=True):
        if isinstance(result, Exception):
            log.warning("Service close error", service=type(service).__name__, error=result)

    log.info("Service container closed")
