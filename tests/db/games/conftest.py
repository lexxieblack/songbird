from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from songbird.config import Settings
from songbird.db.session import Database
from tests.support.public_database import PUBLIC_TABLE_NAMES


@pytest.fixture(autouse=True)
async def _truncate(public_engine: AsyncEngine) -> AsyncIterator[None]:
    yield
    async with public_engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {', '.join(PUBLIC_TABLE_NAMES)} CASCADE"))


@pytest.fixture
def db(public_engine: AsyncEngine, settings: Settings) -> Database:
    return Database(settings.db, engine=public_engine)
