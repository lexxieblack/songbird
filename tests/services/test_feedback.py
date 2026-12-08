"""Integration tests for the feedback service."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from songbird.config import Settings
from songbird.db.models.feedback.exceptions import FeedbackChannelNotFoundError, NotForumChannel
from songbird.db.session import Database
from songbird.services.feedback import FeedbackService
from tests.support.discord import make_channel

pytestmark = pytest.mark.db


def _forum() -> Any:
    channel = MagicMock(spec=discord.ForumChannel)
    channel.create_thread = AsyncMock(return_value=SimpleNamespace(id=9001))
    return channel


def _thread(thread_id: int = 9001) -> Any:
    thread = MagicMock(spec=discord.Thread)
    thread.id = thread_id
    thread.archived = False
    thread.send = AsyncMock()
    return thread


def _service(db: Database, settings: Settings) -> FeedbackService:
    return FeedbackService(db, settings)


async def _seed_user(db: Database, user_id: int = 1) -> None:
    async with db.session() as repos:
        await repos.users.ensure(user_id)


async def test_disabled_feedback_channel_is_a_noop(db: Database, fake_bot: Any, settings: Settings) -> None:
    settings.bot.feedback_channel_id = None

    assert await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello") is False


async def test_existing_thread_receives_message(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    await _seed_user(db)
    thread = _thread()
    settings.bot.feedback_channel_id = 500
    async with db.session() as repos:
        await repos.feedback.upsert(1, 9001)
    monkeypatch.setattr(fake_bot, "get_channel", lambda channel_id: thread if channel_id == 9001 else None)

    assert await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello") is True

    assert thread.send.await_args is not None
    assert thread.send.await_args.args == ("hello",)
    assert thread.send.await_args.kwargs["allowed_mentions"].everyone is False


async def test_archived_thread_is_fetched_and_unarchived(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    await _seed_user(db)
    settings.bot.feedback_channel_id = 500
    thread = _thread()
    thread.archived = True
    thread.edit = AsyncMock(return_value=thread)
    async with db.session() as repos:
        await repos.feedback.upsert(1, 9001)

    async def fetch_channel(channel_id: int) -> Any:
        return thread if channel_id == 9001 else None

    monkeypatch.setattr(fake_bot, "get_channel", lambda _channel_id: None)
    monkeypatch.setattr(fake_bot, "fetch_channel", fetch_channel)

    assert await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello") is True

    thread.edit.assert_awaited_once_with(archived=False)
    thread.send.assert_awaited_once()
    async with db.session() as repos:
        stored = await repos.feedback.find(1)
    assert stored is not None
    assert stored.thread_id == 9001


async def test_unarchive_failure_fails_the_send(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    await _seed_user(db)
    settings.bot.feedback_channel_id = 500
    thread = _thread()
    thread.archived = True
    thread.edit = AsyncMock(side_effect=discord.Forbidden(cast(Any, SimpleNamespace(status=403, reason="Forbidden")), "no access"))
    async with db.session() as repos:
        await repos.feedback.upsert(1, 9001)
    monkeypatch.setattr(fake_bot, "get_channel", lambda _channel_id: thread)

    assert await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello") is False

    thread.send.assert_not_awaited()


async def test_thread_send_failure_is_reported(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    await _seed_user(db)
    settings.bot.feedback_channel_id = 500
    thread = _thread()
    thread.send.side_effect = discord.Forbidden(cast(Any, SimpleNamespace(status=403, reason="Forbidden")), "no access")
    async with db.session() as repos:
        await repos.feedback.upsert(1, 9001)
    monkeypatch.setattr(fake_bot, "get_channel", lambda _channel_id: thread)

    assert await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello") is False


async def test_missing_thread_is_created_and_used(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    settings.bot.feedback_channel_id = 500
    forum, thread = _forum(), _thread()
    channels = {500: forum, 9001: thread}
    monkeypatch.setattr(fake_bot, "get_channel", lambda channel_id: channels.get(channel_id))

    await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello")

    forum.create_thread.assert_awaited_once_with(name="Feedback from alice", content="This is feedback from <@1>")
    async with db.session() as repos:
        stored = await repos.feedback.find(1)
    assert stored is not None
    assert stored.thread_id == 9001
    assert thread.send.await_args is not None
    assert thread.send.await_args.args == ("hello",)


async def test_created_thread_missing_from_cache_skips_send(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    settings.bot.feedback_channel_id = 500
    forum = _forum()
    monkeypatch.setattr(fake_bot, "get_channel", lambda channel_id: forum if channel_id == 500 else None)

    assert await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello") is False

    async with db.session() as repos:
        stored = await repos.feedback.find(1)
    assert stored is not None
    assert stored.thread_id == 9001
    assert forum.create_thread.await_count == 1


async def test_create_thread_permission_failure_returns_false(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    settings.bot.feedback_channel_id = 500
    forum = _forum()
    forum.create_thread = AsyncMock(
        side_effect=discord.Forbidden(cast(Any, SimpleNamespace(status=403, reason="Forbidden")), "no access")
    )
    monkeypatch.setattr(fake_bot, "get_channel", lambda channel_id: forum if channel_id == 500 else None)

    assert await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello") is False


async def test_unexpected_create_thread_error_returns_false(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    settings.bot.feedback_channel_id = 500
    forum = _forum()
    forum.create_thread = AsyncMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr(fake_bot, "get_channel", lambda channel_id: forum if channel_id == 500 else None)

    assert await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello") is False


async def test_missing_forum_channel_raises(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    settings.bot.feedback_channel_id = 500
    monkeypatch.setattr(fake_bot, "get_channel", lambda _channel_id: None)

    with pytest.raises(FeedbackChannelNotFoundError):
        await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello")


async def test_non_forum_channel_raises(db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings) -> None:
    settings.bot.feedback_channel_id = 500
    monkeypatch.setattr(fake_bot, "get_channel", lambda _channel_id: make_channel())

    with pytest.raises(NotForumChannel):
        await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello")


async def test_deleted_thread_is_recreated(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    settings.bot.feedback_channel_id = 500
    await _seed_user(db)
    async with db.session() as repos:
        await repos.feedback.upsert(1, 9001)

    forum = _forum()
    forum.create_thread = AsyncMock(return_value=SimpleNamespace(id=9002))
    new_thread = _thread(9002)
    channels = {500: forum, 9002: new_thread}
    monkeypatch.setattr(fake_bot, "get_channel", lambda channel_id: channels.get(channel_id))

    assert await _service(db, settings).send(fake_bot, user_id=1, user_name="alice", message="hello") is True

    async with db.session() as repos:
        stored = await repos.feedback.find(1)
    assert stored is not None
    assert stored.thread_id == 9002
    assert new_thread.send.await_args is not None


async def test_duplicate_thread_claim_returns_false(
    db: Database, monkeypatch: pytest.MonkeyPatch, fake_bot: Any, settings: Settings
) -> None:
    settings.bot.feedback_channel_id = 500
    await _seed_user(db, 1)
    await _seed_user(db, 2)
    async with db.session() as repos:
        await repos.feedback.upsert(1, 9001)

    forum = _forum()
    monkeypatch.setattr(fake_bot, "get_channel", lambda channel_id: forum if channel_id == 500 else None)

    assert await _service(db, settings).send(fake_bot, user_id=2, user_name="bob", message="hello") is False
    async with db.session() as repos:
        assert await repos.feedback.find(2) is None
