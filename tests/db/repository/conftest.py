"""Postgres harness for the public-schema repositories.

Uses its own container (or ``TEST_PUBLIC_DATABASE_URL``) so the legacy test
harness in ``tests/support/database.py`` stays untouched. The database is
destructive: it drops and recreates the public-schema tables.
"""

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import psycopg
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

MIGRATIONS = Path(__file__).resolve().parents[3] / "database" / "public"
TABLE_NAMES = (
    "audit_log",
    "blackwall",
    "guild_ban",
    "user_ban",
    "feedback_thread",
    "message",
    "conversation",
    "user_profile",
    "bot_user",
    "guild_settings",
    "guild",
)


def _destroy_statements() -> tuple[str, str]:
    tables = ", ".join(TABLE_NAMES)
    return (
        f"DROP TABLE IF EXISTS {tables} CASCADE",
        "DROP FUNCTION IF EXISTS set_updated_at() CASCADE",
    )


async def apply_public_migrations(url: str) -> None:
    raw = url.replace("postgresql+psycopg", "postgresql")
    async with await psycopg.AsyncConnection.connect(raw, autocommit=True) as conn:
        for statement in _destroy_statements():
            await conn.execute(statement)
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


@pytest.fixture(autouse=True)
async def _truncate(public_engine: AsyncEngine) -> AsyncIterator[None]:
    yield
    async with public_engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {', '.join(TABLE_NAMES)} CASCADE"))
