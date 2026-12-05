"""Integration tests for the bot settings service."""

import pytest

from songbird.db.models.management.bot_settings import BotStatus, UpdateBotSettings
from songbird.db.session import Database
from songbird.services.bot_settings import BotSettingsService

pytestmark = pytest.mark.db


async def test_find_missing_returns_none(db: Database) -> None:
    assert await BotSettingsService(db).find() is None


async def test_ensure_seeds_then_preserves_and_update_changes(db: Database) -> None:
    service = BotSettingsService(db)

    created = await service.ensure("online", "Hello")
    assert created.status is BotStatus.ONLINE
    assert created.activity == "Hello"

    ensured = await service.ensure("dnd", "Ignored")
    assert ensured.status is BotStatus.ONLINE
    assert ensured.activity == "Hello"

    updated = await service.update(UpdateBotSettings(status=BotStatus.DND, activity="New"))
    assert updated.status is BotStatus.DND
    assert updated.activity == "New"

    cleared = await service.update(UpdateBotSettings(activity=None))
    assert cleared.activity is None
    assert await service.find() == cleared
