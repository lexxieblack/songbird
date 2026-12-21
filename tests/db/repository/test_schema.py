"""Schema parity between the tracked migrations and the SQLAlchemy metadata."""

import re

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.base import metadata

pytestmark = pytest.mark.db

TRIGGERS = {
    "guild_set_updated_at",
    "guild_settings_set_updated_at",
    "guild_settings_ai_set_updated_at",
    "guild_settings_netwatch_set_updated_at",
    "guild_settings_roles_set_updated_at",
    "user_settings_set_updated_at",
    "user_memory_set_updated_at",
    "blackwall_set_updated_at",
    "bot_settings_set_updated_at",
    "game_set_updated_at",
    "game_stats_set_updated_at",
    "game_wallet_set_updated_at",
    "guild_games_settings_set_updated_at",
    "user_games_settings_set_updated_at",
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


async def test_column_types_and_nullability_match_metadata(public_session: AsyncSession) -> None:
    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    for table in metadata.tables.values():
        rows = await public_session.execute(
            text(
                "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull "
                "FROM pg_attribute a "
                "JOIN pg_class c ON c.oid = a.attrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = :table AND a.attnum > 0 AND NOT a.attisdropped"
            ),
            {"table": table.name},
        )
        actual = {name: (data_type, not_null) for name, data_type, not_null in rows}
        expected = {column.name: (column.type.compile(dialect=dialect).lower(), not column.nullable) for column in table.columns}

        assert actual == expected, table.name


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


def _normalise_sql(rendered: str) -> str:
    return re.sub(r"[\s()]|::\w+", "", rendered)


async def test_index_definitions_match_metadata(public_session: AsyncSession) -> None:
    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    for table in metadata.tables.values():
        expected: dict[str, tuple[bool, str]] = {}
        for index in table.indexes:
            where = index.dialect_options["postgresql"]["where"]
            predicate = ""
            if where is not None:
                rendered = str(where.compile(dialect=dialect, compile_kwargs={"literal_binds": True}))
                predicate = _normalise_sql(rendered.replace(f"{table.name}.", ""))
            expected[str(index.name)] = (bool(index.unique), predicate)
        for constraint in table.constraints:
            if isinstance(constraint, UniqueConstraint) and constraint.name is not None:
                expected[str(constraint.name)] = (True, "")

        rows = await public_session.execute(
            text(
                "SELECT i.relname, ix.indisunique, pg_get_expr(ix.indpred, ix.indrelid) "
                "FROM pg_index ix "
                "JOIN pg_class i ON i.oid = ix.indexrelid "
                "JOIN pg_class t ON t.oid = ix.indrelid "
                "JOIN pg_namespace n ON n.oid = t.relnamespace "
                "WHERE n.nspname = 'public' AND t.relname = :table"
            ),
            {"table": table.name},
        )
        actual = {
            str(name): (bool(unique), _normalise_sql(predicate or ""))
            for name, unique, predicate in rows
            if not str(name).endswith("_pkey")
        }

        assert actual == expected, table.name


async def test_foreign_keys_and_checks_match_metadata(public_session: AsyncSession) -> None:
    delete_actions = {
        "a": "NO ACTION",
        "r": "RESTRICT",
        "c": "CASCADE",
        "n": "SET NULL",
        "d": "SET DEFAULT",
    }

    for table in metadata.tables.values():
        expected_checks = {
            str(constraint.name)
            for constraint in table.constraints
            if isinstance(constraint, CheckConstraint) and constraint.name is not None
        }
        expected_fks = {
            str(constraint.name): constraint.ondelete or "NO ACTION"
            for constraint in table.foreign_key_constraints
            if constraint.name is not None
        }

        rows = await public_session.execute(
            text(
                "SELECT c.conname, c.contype, c.confdeltype FROM pg_constraint c "
                "JOIN pg_class t ON t.oid = c.conrelid "
                "JOIN pg_namespace n ON n.oid = t.relnamespace "
                "WHERE n.nspname = 'public' AND t.relname = :table AND c.contype IN ('c', 'f')"
            ),
            {"table": table.name},
        )

        actual_checks: set[str] = set()
        actual_fks: dict[str, str] = {}
        for name, constraint_type, delete_type in rows:
            if constraint_type == "c":
                actual_checks.add(str(name))
            else:
                actual_fks[str(name)] = delete_actions[str(delete_type)]

        assert actual_checks == expected_checks, table.name
        assert actual_fks == expected_fks, table.name


async def test_primary_key_names_match_metadata(public_session: AsyncSession) -> None:
    for table in metadata.tables.values():
        rows = await public_session.execute(
            text(
                "SELECT c.conname FROM pg_constraint c "
                "JOIN pg_class t ON t.oid = c.conrelid "
                "JOIN pg_namespace n ON n.oid = t.relnamespace "
                "WHERE c.contype = 'p' AND n.nspname = 'public' AND t.relname = :table"
            ),
            {"table": table.name},
        )
        assert set(rows.scalars()) == {table.primary_key.name}, table.name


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
