from datetime import date, datetime

from pydantic import BaseModel, Field
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Table,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from songbird.db.models.base import BaseDBModel, metadata
from songbird.games.daily import Letter

daily_result_table = Table(
    "daily_result",
    metadata,
    Column("puzzle_date", Date, nullable=False),
    Column("answer", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("puzzle_date", name="daily_result_pkey"),
    CheckConstraint("char_length(answer) = 5", name="daily_result_answer_check"),
)


class DailyResult(BaseDBModel):
    puzzle_date: date
    answer: str
    created_at: datetime


daily_play_table = Table(
    "daily_play",
    metadata,
    Column(
        "user_id",
        BigInteger,
        ForeignKey("bot_user.user_id", ondelete="CASCADE", name="daily_play_user_id_fkey"),
        nullable=False,
    ),
    Column("puzzle_date", Date, nullable=False),
    Column("guesses", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("solved", Boolean, nullable=False, server_default="false"),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("streak_after", Integer, nullable=False, server_default="0"),
    PrimaryKeyConstraint("user_id", "puzzle_date", name="daily_play_pkey"),
    CheckConstraint("jsonb_typeof(guesses) = 'array'", name="daily_play_guesses_check"),
    CheckConstraint("streak_after >= 0", name="daily_play_streak_after_check"),
    CheckConstraint("NOT solved OR finished_at IS NOT NULL", name="daily_play_finished_check"),
)

Index("daily_play_date_idx", daily_play_table.c.puzzle_date, daily_play_table.c.solved)


class DailyPlay(BaseDBModel):
    user_id: int
    puzzle_date: date
    guesses: list[str]
    solved: bool
    finished_at: datetime | None
    streak_after: int


class DailyRow(BaseModel):
    guess: str
    results: list[Letter]


class DailyStatus(BaseModel):
    day: date
    rows: list[DailyRow] = Field(default_factory=list)
    solved: bool = False
    finished: bool = False
    streak: int = 0
    max_guesses: int = 6
    answer: str | None = None
    bonus: int = 0


class DailyLeaderboardSeed(BaseModel):
    user_id: int
    last_solved: date
    last_streak: int
    total_solved: int
    last_finished_at: datetime | None


class DailyLeaderboardRow(BaseModel):
    user_id: int
    current_streak: int
    total_solved: int
    finished_today: datetime | None


class DailyStats(BaseModel):
    current_streak: int = 0
    total_solved: int = 0
