from datetime import UTC, datetime

from songbird.db.models.management.bot_settings import BotSettings, BotStatus

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def make_bot_settings(status: BotStatus = BotStatus.ONLINE, activity: str | None = "Hello World") -> BotSettings:
    return BotSettings(id=1, status=status, activity=activity, created_at=NOW, updated_at=NOW)
