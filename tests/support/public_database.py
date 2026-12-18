"""Shared Postgres harness for the public-schema models and services."""

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import psycopg
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

MIGRATIONS = Path(__file__).resolve().parents[2] / "database" / "public"
PUBLIC_TABLE_NAMES = (
    "daily_play",
    "daily_result",
    "game_ledger",
    "game_wallet",
    "game_stats",
    "game_message",
    "game_player",
    "game",
    "guild_games_settings",
    "user_games_settings",
    "audit_log",
    "blackwall",
    "bot_settings",
    "guild_ban",
    "user_ban",
    "feedback_thread",
    "message_file",
    "message",
    "conversation",
    "user_settings",
    "user_memory",
    "bot_user",
    "guild_settings",
    "guild_settings_ai",
    "guild_settings_netwatch",
    "guild_settings_roles",
    "guild",
    "guild_member_roles",
)


async def apply_public_migrations(url: str) -> None:
    raw = url.replace("postgresql+psycopg", "postgresql")
    async with await psycopg.AsyncConnection.connect(raw, autocommit=True) as conn:
        await conn.execute(f"DROP TABLE IF EXISTS {', '.join(PUBLIC_TABLE_NAMES)} CASCADE")
        await conn.execute("DROP FUNCTION IF EXISTS set_updated_at() CASCADE")
        for migration in sorted(MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql")):
            await conn.execute(migration.read_text())


@pytest.fixture(scope="session")
def public_postgres_url() -> Iterator[str]:
    if override := os.environ.get("TEST_PUBLIC_DATABASE_URL"):
        yield override
        return

    from testcontainers.community.postgres import PostgresContainer

    try:
        container = PostgresContainer("postgres:16-alpine", driver="psycopg")
        container.start()
    except Exception as exc:  # noqa: BLE001 - Docker absence is environmental
        pytest.skip(
            f"Docker unavailable for the public-schema harness (set TEST_PUBLIC_DATABASE_URL to use an existing database): {exc}"
        )
    try:
        yield container.get_connection_url()
    finally:
        container.stop()


@pytest_asyncio.fixture(scope="session")
async def public_engine(public_postgres_url: str) -> AsyncIterator[AsyncEngine]:
    await apply_public_migrations(public_postgres_url)
    engine = create_async_engine(public_postgres_url)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def public_session(public_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with async_sessionmaker(public_engine, expire_on_commit=False, autoflush=False)() as session:
        try:
            yield session
        finally:
            await session.rollback()
