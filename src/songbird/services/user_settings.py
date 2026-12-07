"""Per-user settings with a short TTL cache for hot chat paths."""

from cachetools import TTLCache
from structlog import BoundLogger

from songbird.db.models.registry.user_settings import UpdateUserSettings, UserSettingsRow
from songbird.db.session import Database
from songbird.models.user_settings import UserSettings
from songbird.utils.logging import get_logger


class UserSettingsService:
    def __init__(self, db: Database, logger: BoundLogger | None = None) -> None:
        self.db = db
        self.logger = logger or get_logger(__name__)
        # Negative results are cached too: users who never opened the panel are the common case.
        self._cache: TTLCache[int, UserSettings] = TTLCache[int, UserSettings](maxsize=4096, ttl=60)

    def invalidate(self, user_id: int) -> None:
        self._cache.pop(user_id, None)

    async def get(self, user_id: int) -> UserSettings:
        cached = self._cache.get(user_id)
        if cached is not None:
            return cached

        async with self.db.session() as repos:
            row = await repos.user_settings.find(user_id)

        settings = self._compose(row)
        self._cache[user_id] = settings
        return settings

    async def ensure(self, user_id: int) -> UserSettings:
        async with self.db.session() as repos:
            await repos.users.ensure(user_id)
            row = await repos.user_settings.ensure(user_id)

        settings = self._compose(row)
        self._cache[user_id] = settings
        return settings

    async def update(self, user_id: int, patch: UpdateUserSettings) -> UserSettings:
        async with self.db.session() as repos:
            await repos.users.ensure(user_id)
            await repos.user_settings.ensure(user_id)
            row = await repos.user_settings.update(user_id, patch)

        settings = self._compose(row)
        self._cache[user_id] = settings
        return settings

    @staticmethod
    def _compose(row: UserSettingsRow | None) -> UserSettings:
        if row is None:
            return UserSettings()
        return UserSettings(
            chat_ephemeral=row.chat_ephemeral,
            chat_search_enabled=row.chat_search_enabled,
            memory_enabled=row.memory_enabled,
            chat_hint_seen=row.chat_hint_seen,
        )
