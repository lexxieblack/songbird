"""Integration tests for the feedback pointer repository."""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.feedback.exceptions import FeedbackThreadAlreadyClaimedError
from songbird.db.repositories.feedback.thread import FeedbackThreadRepository
from songbird.db.repositories.registry.bot_user import BotUserRepository

pytestmark = pytest.mark.db


async def test_upsert_replaces_the_pointer(public_session: AsyncSession) -> None:
    await BotUserRepository(public_session).ensure(1)
    await public_session.commit()

    repo = FeedbackThreadRepository(public_session)
    first = await repo.upsert(1, 10)
    await public_session.commit()
    second = await repo.upsert(1, 11)
    await public_session.commit()

    assert first.thread_id == 10
    assert second.thread_id == 11
    fetched = await repo.find(1)
    assert fetched is not None
    assert fetched.thread_id == 11


async def test_duplicate_thread_claim_keeps_the_transaction_usable(public_session: AsyncSession) -> None:
    await BotUserRepository(public_session).ensure(1)
    await BotUserRepository(public_session).ensure(2)
    await FeedbackThreadRepository(public_session).upsert(1, 100)
    await public_session.commit()

    with pytest.raises(FeedbackThreadAlreadyClaimedError):
        await FeedbackThreadRepository(public_session).upsert(2, 100)

    # The savepoint rolled back; the outer transaction is still alive.
    assert (await public_session.execute(text("SELECT 1"))).scalar_one() == 1
    assert await FeedbackThreadRepository(public_session).find(2) is None
    await public_session.commit()


async def test_delete_returns_whether_a_row_existed(public_session: AsyncSession) -> None:
    await BotUserRepository(public_session).ensure(1)
    await FeedbackThreadRepository(public_session).upsert(1, 10)
    await public_session.commit()

    repo = FeedbackThreadRepository(public_session)
    assert await repo.delete(1) is True
    await public_session.commit()
    assert await repo.delete(1) is False
