"""Offline tests for the feedback model."""

from datetime import UTC, datetime

from songbird.db.models.feedback.exceptions import FeedbackThreadAlreadyClaimedError
from songbird.db.models.feedback.thread import FeedbackThread, feedback_thread_table

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def test_feedback_thread_table_shape() -> None:
    assert feedback_thread_table.schema is None
    assert set(feedback_thread_table.columns.keys()) == {"user_id", "thread_id", "created_at"}
    assert list(feedback_thread_table.primary_key.columns.keys()) == ["user_id"]

    foreign_key = next(iter(feedback_thread_table.c.user_id.foreign_keys))
    assert foreign_key.target_fullname == "bot_user.user_id"
    assert foreign_key.ondelete == "CASCADE"

    unique_names = {
        constraint.name for constraint in feedback_thread_table.constraints if constraint.name == "feedback_thread_thread_id_key"
    }
    assert unique_names == {"feedback_thread_thread_id_key"}


def test_feedback_thread_reads_rows() -> None:
    thread = FeedbackThread.model_validate({"user_id": 1, "thread_id": 2, "created_at": NOW})

    assert thread.thread_id == 2


def test_claimed_thread_exception_keeps_data() -> None:
    error = FeedbackThreadAlreadyClaimedError(data={"user_id": 1, "thread_id": 2})

    assert str(error) == "Feedback thread already belongs to another user"
    assert error.data == {"user_id": 1, "thread_id": 2}
