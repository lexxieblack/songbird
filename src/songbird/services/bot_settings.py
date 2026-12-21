"""Bot-wide runtime settings (presence)."""

from structlog import BoundLogger

from songbird.db.models.management.bot_settings import BotSettings, UpdateBotSettings
from songbird.db.session import Database
from songbird.utils.logging import get_logger


class BotSettingsService:
    def __init__(self, db: Database, logger: BoundLogger | None = None) -> None:
        self.db = db
        self.logger = logger or get_logger(__name__)

    async def ensure(self, status: str, activity: str | None) -> BotSettings:
        async with self.db.session() as repos:
            return await repos.bot_settings.ensure(status, activity)

    async def find(self) -> BotSettings | None:
        async with self.db.session() as repos:
            return await repos.bot_settings.find()

    async def update(self, patch: UpdateBotSettings) -> BotSettings:
        async with self.db.session() as repos:
            return await repos.bot_settings.update(patch)
