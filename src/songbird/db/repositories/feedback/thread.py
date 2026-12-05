from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.feedback.exceptions import FeedbackThreadAlreadyClaimedError
from songbird.db.models.feedback.thread import FeedbackThread, feedback_thread_table
from songbird.db.repositories._errors import violated_constraint


@dataclass
class FeedbackThreadRepository:
    session: AsyncSession

    async def find(self, user_id: int) -> FeedbackThread | None:
        stmt = select(feedback_thread_table).where(feedback_thread_table.c.user_id == user_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return FeedbackThread.model_validate(row) if row is not None else None

    async def upsert(self, user_id: int, thread_id: int) -> FeedbackThread:
        """Point an existing user at ``thread_id``, replacing any previous pointer.

        A savepoint keeps a duplicate ``thread_id`` from aborting the caller's transaction.
        """
        stmt = (
            pg_insert(feedback_thread_table)
            .values(user_id=user_id, thread_id=thread_id)
            .on_conflict_do_update(
                index_elements=[feedback_thread_table.c.user_id],
                set_={"thread_id": thread_id, "created_at": func.now()},
            )
            .returning(feedback_thread_table)
        )
        try:
            async with self.session.begin_nested():
                result = await self.session.execute(stmt)
                row = result.mappings().one()
        except IntegrityError as e:
            if violated_constraint(e) == "feedback_thread_thread_id_key":
                raise FeedbackThreadAlreadyClaimedError(data={"user_id": user_id, "thread_id": thread_id}) from e
            raise

        return FeedbackThread.model_validate(row)

    async def delete(self, user_id: int) -> bool:
        stmt = (
            delete(feedback_thread_table)
            .where(feedback_thread_table.c.user_id == user_id)
            .returning(feedback_thread_table.c.user_id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None
