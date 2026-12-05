"""Schema parity between the tracked migrations and the SQLAlchemy metadata."""

import pytest
from sqlalchemy import UniqueConstraint, text
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.base import metadata

pytestmark = pytest.mark.db

TRIGGERS = {
    "guild_set_updated_at",
    "guild_settings_set_updated_at",
    "user_profile_set_updated_at",
    "blackwall_set_updated_at",
}


async def test_all_metadata_tables_exist(public_session: AsyncSession) -> None:
    rows = await public_session.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"))

    assert set(rows.scalars()) == set(metadata.tables)


async def test_columns_match_metadata(public_session: AsyncSession) -> None:
    for table in metadata.tables.values():
        rows = await public_session.execute(
            text("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = :table"),
            {"table": table.name},
        )
        assert set(rows.scalars()) == {column.name for column in table.columns}, table.name


async def test_indexes_match_metadata(public_session: AsyncSession) -> None:
    for table in metadata.tables.values():
        expected: set[str] = {str(index.name) for index in table.indexes}
        expected |= {
            str(constraint.name)
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint) and constraint.name is not None
        }

        rows = await public_session.execute(
            text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public' AND tablename = :table"),
            {"table": table.name},
        )
        actual = {str(name) for name in rows.scalars() if not str(name).endswith("_pkey")}

        assert actual == expected, table.name


async def test_updated_at_triggers_exist(public_session: AsyncSession) -> None:
    rows = await public_session.execute(
        text(
            "SELECT t.tgname FROM pg_trigger t "
            "JOIN pg_class c ON c.oid = t.tgrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE NOT t.tgisinternal AND n.nspname = 'public'"
        )
    )

    assert set(rows.scalars()) == TRIGGERS
