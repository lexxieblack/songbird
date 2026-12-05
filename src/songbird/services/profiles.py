"""User memory shown to the model."""

from structlog import BoundLogger

from songbird.db.models.chat.user_profile import UserProfile
from songbird.db.session import Database
from songbird.utils.logging import get_logger


class ProfileService:
    def __init__(self, db: Database, logger: BoundLogger | None = None) -> None:
        self.db = db
        self.logger = logger or get_logger(__name__)

    async def find(self, user_id: int) -> UserProfile | None:
        async with self.db.session() as repos:
            return await repos.profiles.find(user_id)

    async def save(self, user_id: int, memory: str | None) -> UserProfile:
        async with self.db.session() as repos:
            await repos.users.ensure(user_id)
            return await repos.profiles.upsert(user_id, memory)
