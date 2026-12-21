"""Read-only SQL against Songbird's ``public`` schema.

Every function takes a DB-API cursor so the same SQL runs under Django's connection and under a
plain psycopg connection in tests. Parameters are always bound, never interpolated.
"""

from datetime import date, datetime
from typing import Any

BLACKWALL_ACTIONS = ("blackwall_log", "blackwall_warn", "blackwall_kick", "blackwall_ban")
_AVERAGE_GAME_STATUSES = ("finished", "abandoned", "expired")


def _rows(cursor: Any) -> list[dict[str, Any]]:
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def _one(cursor: Any) -> dict[str, Any] | None:
    rows = _rows(cursor)
    return rows[0] if rows else None


def guild_row(cursor: Any, guild_id: int) -> dict[str, Any] | None:
    cursor.execute("SELECT guild_id, joined_at, left_at FROM guild WHERE guild_id = %s", [guild_id])
    return _one(cursor)


def active_guild_ids(cursor: Any) -> list[int]:
    cursor.execute("SELECT guild_id FROM guild WHERE left_at IS NULL ORDER BY joined_at")
    return [row[0] for row in cursor.fetchall()]


def bot_user_exists(cursor: Any, user_id: int) -> bool:
    cursor.execute("SELECT 1 FROM bot_user WHERE user_id = %s", [user_id])
    return cursor.fetchone() is not None


def daily_status(cursor: Any, user_id: int) -> dict[str, Any]:
    cursor.execute("SELECT puzzle_date FROM daily_result WHERE puzzle_date <= CURRENT_DATE ORDER BY puzzle_date DESC LIMIT 1")
    result = _one(cursor)
    if result is None:
        return {"available": False}
    puzzle_date: date = result["puzzle_date"]
    cursor.execute(
        "SELECT solved, streak_after FROM daily_play WHERE user_id = %s AND puzzle_date = %s",
        [user_id, puzzle_date],
    )
    play = _one(cursor)
    return {
        "available": True,
        "puzzle_date": puzzle_date,
        "played": play is not None,
        "solved": bool(play["solved"]) if play else False,
        "streak": int(play["streak_after"]) if play else 0,
    }


def game_activity(cursor: Any, guild_id: int, since: datetime) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT created_at::date AS day, COUNT(*) AS matches
        FROM game
        WHERE guild_id = %s AND created_at >= %s AND status = ANY(%s)
        GROUP BY 1 ORDER BY 1
        """,
        [guild_id, since, list(_AVERAGE_GAME_STATUSES)],
    )
    per_day = _rows(cursor)

    cursor.execute(
        """
        SELECT kind, COUNT(*) AS matches
        FROM game
        WHERE guild_id = %s AND created_at >= %s AND status = ANY(%s)
        GROUP BY 1 ORDER BY matches DESC, kind
        """,
        [guild_id, since, list(_AVERAGE_GAME_STATUSES)],
    )
    per_kind = _rows(cursor)

    cursor.execute(
        """
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE status = 'finished') AS finished,
            COUNT(*) FILTER (WHERE status <> 'finished') AS abandoned
        FROM game
        WHERE guild_id = %s AND created_at >= %s AND status = ANY(%s)
        """,
        [guild_id, since, list(_AVERAGE_GAME_STATUSES)],
    )
    totals = _one(cursor) or {"total": 0, "finished": 0, "abandoned": 0}

    cursor.execute(
        """
        SELECT COUNT(DISTINCT gp.user_id) AS players
        FROM game g JOIN game_player gp ON gp.game_id = g.game_id
        WHERE g.guild_id = %s AND g.created_at >= %s AND g.status = ANY(%s)
        """,
        [guild_id, since, list(_AVERAGE_GAME_STATUSES)],
    )
    players = _one(cursor) or {"players": 0}

    return {
        "total": int(totals["total"]),
        "finished": int(totals["finished"]),
        "abandoned": int(totals["abandoned"]),
        "players": int(players["players"]),
        "per_day": per_day,
        "per_kind": per_kind,
    }


def guild_leaderboard(cursor: Any, guild_id: int, limit: int = 15) -> list[dict[str, Any]]:
    cursor.execute(
        """
        SELECT user_id, SUM(wins) AS wins, SUM(losses) AS losses, SUM(draws) AS draws
        FROM game_stats
        WHERE guild_id = %s
        GROUP BY user_id
        ORDER BY wins DESC, (SUM(wins) + SUM(losses) + SUM(draws)) DESC, user_id
        LIMIT %s
        """,
        [guild_id, limit],
    )
    return _rows(cursor)


def user_guild_stats(cursor: Any, guild_id: int, user_id: int) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT COALESCE(SUM(wins), 0) AS wins, COALESCE(SUM(losses), 0) AS losses,
               COALESCE(SUM(draws), 0) AS draws, COUNT(*) AS kinds
        FROM game_stats WHERE guild_id = %s AND user_id = %s
        """,
        [guild_id, user_id],
    )
    totals = _one(cursor) or {"wins": 0, "losses": 0, "draws": 0, "kinds": 0}
    cursor.execute(
        """
        SELECT kind, wins, losses, draws FROM game_stats
        WHERE guild_id = %s AND user_id = %s
        ORDER BY wins DESC, (wins + losses + draws) DESC LIMIT 1
        """,
        [guild_id, user_id],
    )
    favourite = _one(cursor)
    return {
        "wins": int(totals["wins"]),
        "losses": int(totals["losses"]),
        "draws": int(totals["draws"]),
        "played": int(totals["wins"]) + int(totals["losses"]) + int(totals["draws"]),
        "favourite": favourite["kind"] if favourite else None,
    }


def user_dossier(cursor: Any, user_id: int) -> dict[str, Any]:
    """Account age plus global game record for the personal dossier card."""
    cursor.execute("SELECT first_seen_at, last_seen_at FROM bot_user WHERE user_id = %s", [user_id])
    seen = _one(cursor) or {"first_seen_at": None, "last_seen_at": None}
    cursor.execute(
        """
        SELECT COALESCE(SUM(wins), 0) AS wins, COALESCE(SUM(losses), 0) AS losses,
               COALESCE(SUM(draws), 0) AS draws
        FROM game_stats WHERE user_id = %s AND guild_id IS NULL
        """,
        [user_id],
    )
    totals = _one(cursor) or {"wins": 0, "losses": 0, "draws": 0}
    cursor.execute(
        """
        SELECT kind FROM game_stats
        WHERE user_id = %s AND guild_id IS NULL
        ORDER BY wins DESC, (wins + losses + draws) DESC LIMIT 1
        """,
        [user_id],
    )
    favourite = _one(cursor)
    return {
        "first_seen_at": seen["first_seen_at"],
        "last_seen_at": seen["last_seen_at"],
        "wins": int(totals["wins"]),
        "losses": int(totals["losses"]),
        "draws": int(totals["draws"]),
        "played": int(totals["wins"]) + int(totals["losses"]) + int(totals["draws"]),
        "favourite": favourite["kind"] if favourite else None,
    }


def wallet(cursor: Any, user_id: int) -> dict[str, Any]:
    cursor.execute(
        "SELECT balance, lifetime_earned, last_claim_on FROM game_wallet WHERE user_id = %s",
        [user_id],
    )
    return _one(cursor) or {"balance": 0, "lifetime_earned": 0, "last_claim_on": None}


def ledger_page(cursor: Any, user_id: int, page: int, per_page: int = 50) -> tuple[list[dict[str, Any]], int]:
    cursor.execute("SELECT COUNT(*) FROM game_ledger WHERE user_id = %s", [user_id])
    total = int(cursor.fetchone()[0])
    cursor.execute(
        """
        SELECT entry_id, delta, reason, balance_after, created_at
        FROM game_ledger WHERE user_id = %s
        ORDER BY created_at DESC, entry_id DESC
        LIMIT %s OFFSET %s
        """,
        [user_id, per_page, max(page - 1, 0) * per_page],
    )
    return _rows(cursor), total


def chat_activity(cursor: Any, guild_id: int, since: datetime) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT m.created_at::date AS day,
               COUNT(*) AS total,
               COUNT(*) FILTER (WHERE m.role = 'user') AS user_messages,
               COUNT(*) FILTER (WHERE m.role = 'model') AS model_messages,
               COUNT(DISTINCT m.author_id) FILTER (WHERE m.role = 'user') AS authors
        FROM message m JOIN conversation c ON c.id = m.conversation_id
        WHERE c.scope = 'guild' AND c.guild_id = %s AND m.created_at >= %s
        GROUP BY 1 ORDER BY 1
        """,
        [guild_id, since],
    )
    per_day = _rows(cursor)
    return {
        "total": sum(int(row["total"]) for row in per_day),
        "user_messages": sum(int(row["user_messages"]) for row in per_day),
        "model_messages": sum(int(row["model_messages"]) for row in per_day),
        "per_day": per_day,
    }


def active_authors(cursor: Any, guild_id: int, since: datetime) -> int:
    cursor.execute(
        """
        SELECT COUNT(DISTINCT m.author_id)
        FROM message m JOIN conversation c ON c.id = m.conversation_id
        WHERE c.scope = 'guild' AND c.guild_id = %s AND m.created_at >= %s
          AND m.role = 'user' AND m.author_id IS NOT NULL
        """,
        [guild_id, since],
    )
    return int(cursor.fetchone()[0])


def audit_actions(cursor: Any, guild_id: int, since: datetime) -> dict[str, int]:
    cursor.execute(
        """
        SELECT action, COUNT(*) AS count FROM audit_log
        WHERE guild_id = %s AND created_at >= %s
        GROUP BY action ORDER BY action
        """,
        [guild_id, since],
    )
    return {row["action"]: int(row["count"]) for row in _rows(cursor)}


def recent_audit(cursor: Any, guild_id: int, limit: int = 25) -> list[dict[str, Any]]:
    cursor.execute(
        """
        SELECT id, action, actor_id, target_id, channel_id, created_at
        FROM audit_log WHERE guild_id = %s
        ORDER BY created_at DESC, id DESC LIMIT %s
        """,
        [guild_id, limit],
    )
    return _rows(cursor)


def guild_games_settings(cursor: Any, guild_id: int) -> dict[str, Any]:
    cursor.execute(
        "SELECT enabled, daily_channel_id FROM guild_games_settings WHERE guild_id = %s",
        [guild_id],
    )
    return _one(cursor) or {"enabled": True, "daily_channel_id": None}
