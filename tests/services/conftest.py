from collections.abc import AsyncIterator
from typing import cast

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from songbird.config import Settings
from songbird.db.session import Database
from tests.support.public_database import PUBLIC_TABLE_NAMES


@pytest.fixture(autouse=True)
async def _truncate(request: pytest.FixtureRequest) -> AsyncIterator[None]:
    # Requesting the container eagerly would make every unit test need Docker.
    engine = cast(AsyncEngine, request.getfixturevalue("public_engine")) if request.node.get_closest_marker("db") else None
    yield
    if engine is not None:
        async with engine.begin() as conn:
            await conn.execute(text(f"TRUNCATE {', '.join(PUBLIC_TABLE_NAMES)} CASCADE"))


@pytest.fixture
def db(public_engine: AsyncEngine, settings: Settings) -> Database:
    return Database(settings.db, engine=public_engine)
