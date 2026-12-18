"""Lazy Songbird service handles for dashboard writes and settings reads."""

from typing import Any

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import connection
from pydantic import BaseModel, ConfigDict

from songbird.db.session import Database
from songbird.services.memory import MemoryService
from songbird.services.server_settings import ServerSettingsService
from songbird.services.user_settings import UserSettingsService


class WebServices(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    db: Database
    user_settings: UserSettingsService
    memory: MemoryService
    server_settings: ServerSettingsService

    async def close(self) -> None:
        await self.db.close()


_services: WebServices | None = None


def get_services() -> WebServices:
    global _services
    if _services is None:
        db = Database(settings.SONGBIRD_SETTINGS.db)
        _services = WebServices(
            db=db,
            user_settings=UserSettingsService(db),
            memory=MemoryService(db),
            server_settings=ServerSettingsService(db),
        )
    return _services


def reset_services() -> None:
    global _services
    _services = None


def _run_query(query: Any, *args: Any) -> Any:
    with connection.cursor() as cursor:
        return query(cursor, *args)


async def run_query(query: Any, *args: Any) -> Any:
    """Run a read-only query from dashboard.queries off the event loop."""
    return await sync_to_async(_run_query, thread_sensitive=True)(query, *args)
