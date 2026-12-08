"""Feedback thread routing."""

from discord import AllowedMentions, Bot, DiscordException, Forbidden, ForumChannel, NotFound, Thread
from structlog import BoundLogger

from songbird.config import Settings
from songbird.db.models.feedback.exceptions import (
    FeedbackChannelNotFoundError,
    FeedbackThreadAlreadyClaimedError,
    NotForumChannel,
)
from songbird.db.session import Database
from songbird.utils.logging import get_logger


class FeedbackService:
    def __init__(self, db: Database, settings: Settings, logger: BoundLogger | None = None) -> None:
        self.db = db
        self.thread_channel_id = settings.bot.feedback_channel_id
        self.logger = logger or get_logger(__name__)

    async def send(self, bot: Bot, *, user_id: int, user_name: str, message: str) -> bool:
        if not self.thread_channel_id:
            return False

        async with self.db.session() as repos:
            thread = await repos.feedback.find(user_id)

        thread_id = thread.thread_id if thread is not None else 0
        channel = await self._thread_channel(bot, thread_id)
        if channel is None:
            if thread is not None:
                # The stored thread was deleted; forget it and open a fresh one instead of failing forever.
                self.logger.info("Feedback thread missing, recreating", user_id=user_id, username=user_name, thread_id=thread_id)
                async with self.db.session() as repos:
                    await repos.feedback.delete(user_id)
            thread_id = await self._create_thread(bot, user_id, user_name)
            channel = await self._thread_channel(bot, thread_id)

        if channel is None:
            if thread_id:
                self.logger.error("Feedback thread unavailable", user_id=user_id, username=user_name, thread_id=thread_id)
            return False

        if channel.archived:
            try:
                await channel.edit(archived=False)
            except DiscordException as e:
                self.logger.exception(
                    "Feedback thread unarchive failed", user_id=user_id, username=user_name, thread_id=thread_id, error=e
                )
                return False

        try:
            await channel.send(message, allowed_mentions=AllowedMentions.none())
        except DiscordException as e:
            self.logger.exception("Feedback message failed", user_id=user_id, username=user_name, thread_id=thread_id, error=e)
            return False

        return True

    async def _create_thread(self, bot: Bot, user_id: int, user_name: str) -> int:
        channel_id = self.thread_channel_id
        # send() returns early when no channel is configured, so this is never None here.
        assert channel_id is not None

        feedback_channel = bot.get_channel(channel_id)
        if not feedback_channel:
            raise FeedbackChannelNotFoundError(data={"channel_id": channel_id})

        if not isinstance(feedback_channel, ForumChannel):
            raise NotForumChannel(data={"channel_id": channel_id})

        try:
            thread = await feedback_channel.create_thread(
                name=f"Feedback from {user_name}",
                content=f"This is feedback from <@{user_id}>",
            )
            async with self.db.session() as repos:
                await repos.users.ensure(user_id)
                await repos.feedback.upsert(user_id, thread.id)
            return thread.id
        except FeedbackThreadAlreadyClaimedError:
            self.logger.exception(
                "Feedback thread already claimed",
                user_id=user_id,
                username=user_name,
                channel_id=self.thread_channel_id,
            )
        except Forbidden:
            self.logger.exception(
                "No permissions to create a thread",
                user_id=user_id,
                username=user_name,
                channel_id=self.thread_channel_id,
            )
        except Exception as e:
            self.logger.exception(
                "Error creating thread",
                user_id=user_id,
                username=user_name,
                channel_id=self.thread_channel_id,
                error=e,
            )

        return 0

    async def _thread_channel(self, bot: Bot, thread_id: int) -> Thread | None:
        if not thread_id:
            return None

        channel = bot.get_channel(thread_id)
        if isinstance(channel, Thread):
            return channel

        try:
            channel = await bot.fetch_channel(thread_id)
        except (NotFound, Forbidden):
            return None
        return channel if isinstance(channel, Thread) else None
