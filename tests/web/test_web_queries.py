"""Aggregation SQL against the real public schema (requires Postgres/Docker)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from dashboard import queries

GUILD_ID = 987_654_321
USER_ID = 987_654_322
OTHER_USER = 987_654_323


def _seed(cursor: psycopg.Cursor) -> None:
    cursor.execute("INSERT INTO guild (guild_id) VALUES (%s)", [GUILD_ID])
    cursor.execute("INSERT INTO bot_user (user_id) VALUES (%s), (%s)", [USER_ID, OTHER_USER])

    # Two finished games (one abandoned), each with two seats.
    for status, kind in (("finished", "connect4"), ("abandoned", "blackjack")):
        game_id = uuid4()
        cursor.execute(
            """
            INSERT INTO game (game_id, kind, guild_id, status, bet, expires_at)
            VALUES (%s, %s, %s, %s, 10, now() + interval '1 day')
            """,
            [game_id, kind, GUILD_ID, status],
        )
        cursor.execute(
            "INSERT INTO game_player (game_id, user_id, seat, outcome, stake) VALUES (%s, %s, 0, 'win', 10), (%s, %s, 1, 'loss', 10)",
            [game_id, USER_ID, game_id, OTHER_USER],
        )

    cursor.execute(
        """
        INSERT INTO game_stats (stat_id, user_id, kind, guild_id, wins, losses, draws)
        VALUES (%s, %s, 'connect4', %s, 3, 1, 0), (%s, %s, 'connect4', %s, 1, 2, 0)
        """,
        [uuid4(), USER_ID, GUILD_ID, uuid4(), OTHER_USER, GUILD_ID],
    )
    cursor.execute(
        """
        INSERT INTO game_stats (stat_id, user_id, kind, guild_id, wins, losses, draws)
        VALUES (%s, %s, 'blackjack', NULL, 5, 2, 0)
        """,
        [uuid4(), USER_ID],
    )
    cursor.execute(
        "INSERT INTO game_wallet (user_id, balance, lifetime_earned) VALUES (%s, 420, 900)",
        [USER_ID],
    )
    cursor.execute(
        """
        INSERT INTO game_ledger (entry_id, user_id, delta, reason, balance_after)
        VALUES (%s, %s, 100, 'claim', 420)
        """,
        [uuid4(), USER_ID],
    )

    conversation_id = uuid4()
    cursor.execute(
        "INSERT INTO conversation (id, scope, guild_id) VALUES (%s, 'guild', %s)",
        [conversation_id, GUILD_ID],
    )
    cursor.execute(
        """
        INSERT INTO message (id, conversation_id, author_id, role, content)
        VALUES (%s, %s, %s, 'user', 'hello'), (%s, %s, NULL, 'model', 'hi')
        """,
        [uuid4(), conversation_id, USER_ID, uuid4(), conversation_id],
    )

    cursor.execute(
        "INSERT INTO audit_log (id, guild_id, actor_id, target_id, action) VALUES (%s, %s, %s, %s, 'blackwall_ban')",
        [uuid4(), GUILD_ID, USER_ID, OTHER_USER],
    )
    cursor.execute(
        "INSERT INTO daily_result (puzzle_date, answer) VALUES (CURRENT_DATE, 'crane') ON CONFLICT (puzzle_date) DO NOTHING",
    )
    cursor.execute(
        "INSERT INTO daily_play (user_id, puzzle_date, guesses, solved, finished_at, streak_after) VALUES (%s, CURRENT_DATE, '[\"crane\"]', TRUE, now(), 4)",
        [USER_ID],
    )


@pytest.mark.db
@pytest.mark.asyncio
async def test_dashboard_queries(public_postgres_url: str, public_engine: AsyncEngine) -> None:
    assert public_engine is not None
    raw = public_postgres_url.replace("postgresql+psycopg", "postgresql")
    since = datetime.now(UTC) - timedelta(days=1)
    connection = psycopg.connect(raw)
    try:
        with connection.cursor() as cursor:
            _seed(cursor)

        with connection.cursor() as cursor:
            guild = queries.guild_row(cursor, GUILD_ID)
            assert guild is not None and guild["left_at"] is None
            assert GUILD_ID in queries.active_guild_ids(cursor)
            assert queries.bot_user_exists(cursor, USER_ID) is True
            assert queries.bot_user_exists(cursor, 1) is False

            activity = queries.game_activity(cursor, GUILD_ID, since)
            assert activity["total"] == 2
            assert activity["finished"] == 1
            assert activity["abandoned"] == 1
            assert activity["players"] == 2
            assert sum(row["matches"] for row in activity["per_kind"]) == 2

            board = queries.guild_leaderboard(cursor, GUILD_ID)
            assert [row["user_id"] for row in board] == [USER_ID, OTHER_USER]

            mine = queries.user_guild_stats(cursor, GUILD_ID, USER_ID)
            assert (mine["wins"], mine["losses"], mine["played"], mine["favourite"]) == (3, 1, 4, "connect4")

            dossier = queries.user_dossier(cursor, USER_ID)
            assert dossier["first_seen_at"] is not None
            assert (dossier["wins"], dossier["losses"], dossier["played"], dossier["favourite"]) == (5, 2, 7, "blackjack")

            wallet = queries.wallet(cursor, USER_ID)
            assert wallet["balance"] == 420 and wallet["lifetime_earned"] == 900
            ledger, total = queries.ledger_page(cursor, USER_ID, 1)
            assert total == 1 and ledger[0]["reason"] == "claim"

            chat = queries.chat_activity(cursor, GUILD_ID, since)
            assert chat["total"] == 2 and chat["user_messages"] == 1 and chat["model_messages"] == 1
            assert queries.active_authors(cursor, GUILD_ID, since) == 1

            assert queries.audit_actions(cursor, GUILD_ID, since) == {"blackwall_ban": 1}
            recent = queries.recent_audit(cursor, GUILD_ID)
            assert recent[0]["action"] == "blackwall_ban"

            daily = queries.daily_status(cursor, USER_ID)
            assert daily["available"] and daily["played"] and daily["solved"] and daily["streak"] == 4

            games = queries.guild_games_settings(cursor, GUILD_ID)
            assert games["enabled"] is True
    finally:
        connection.rollback()
        connection.close()
