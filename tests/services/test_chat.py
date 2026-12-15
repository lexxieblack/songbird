"""Integration tests for the chat service."""

from typing import Any, cast

import pytest

from songbird.config import Settings
from songbird.db.models.chat.conversation import ConversationScope
from songbird.db.models.chat.exceptions import ChatSaveError, ChatUnavailableError, EmptyMessageError
from songbird.db.models.chat.message import MessageRole
from songbird.db.models.registry.user_settings import UpdateUserSettings
from songbird.db.repositories.chat.message import MessageRepository
from songbird.db.session import Database
from songbird.models.conversation import ChatSource, ConversationContext
from songbird.services.attachments import AttachmentLoader
from songbird.services.chat import ChatService
from songbird.services.file_tools import FileToolset
from songbird.services.llm import LLMService
from songbird.services.memory import MemoryService
from songbird.services.user_settings import UserSettingsService
from tests.support.llm import FakeLLMService

pytestmark = pytest.mark.db

DM_CONTEXT = ConversationContext(
    user_id=1,
    username="alice",
    display_name="Alice",
    channel_name="DM with alice",
    scope=ConversationScope.USER,
    source=ChatSource.DM,
)
GUILD_CONTEXT = ConversationContext(
    user_id=7,
    username="bob",
    display_name="Bobby",
    guild_id=10,
    guild_name="Test Guild",
    channel_name="general",
    scope=ConversationScope.GUILD,
    source=ChatSource.MENTION,
)
COMMAND_CONTEXT = ConversationContext(
    user_id=1,
    username="alice",
    display_name="Alice",
    guild_id=10,
    guild_name="Test Guild",
    channel_name="general",
    scope=ConversationScope.USER,
    source=ChatSource.COMMAND,
)


def _service(db: Database, llm: FakeLLMService, settings: Settings) -> ChatService:
    user_settings = UserSettingsService(db)
    memory = MemoryService(db)
    attachments = AttachmentLoader(settings.llm)
    return ChatService(db, cast(LLMService, llm), settings, user_settings, memory, attachments)


async def test_dm_chat_saves_both_messages_with_authors_and_reply_link(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("hello")
    service = _service(db, llm, settings)

    result = await service.reply(context=DM_CONTEXT, message="hi")

    assert result.text == "hello"
    async with db.session() as repos:
        conversation = await repos.conversations.find_user(1)
        assert conversation is not None
        messages = await repos.messages.get_all(conversation.id)
        assert await repos.users.find(1) is not None

    assert [(message.role, message.content, message.author_id) for message in messages] == [
        (MessageRole.USER, "hi", 1),
        (MessageRole.MODEL, "hello", None),
    ]
    assert messages[1].reply_to_id == messages[0].id


async def test_guild_chat_formats_the_author_and_stays_in_the_guild_conversation(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("hello bob")
    service = _service(db, llm, settings)

    result = await service.reply(context=GUILD_CONTEXT, message="hi")

    assert result.text == "hello bob"
    async with db.session() as repos:
        conversation = await repos.conversations.find_guild(10)
        assert conversation is not None
        messages = await repos.messages.get_all(conversation.id)
        assert await repos.guilds.find(10) is not None

    assert messages[0].content == "Bobby (ID: 7, username: bob) in channel general said:\nhi"
    assert messages[0].author_id == 7
    assert isinstance(llm.toolsets[0], FileToolset)


async def test_dm_and_chat_command_share_one_user_conversation(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("dm reply", "command reply")
    service = _service(db, llm, settings)

    await service.reply(context=DM_CONTEXT, message="from dm")
    await service.reply(context=COMMAND_CONTEXT, message="from command")

    async with db.session() as repos:
        conversation = await repos.conversations.find_user(1)
        assert conversation is not None
        messages = await repos.messages.get_all(conversation.id)

    assert [message.content for message in messages] == ["from dm", "dm reply", "from command", "command reply"]
    assert all(message.content != "Alice (ID: 1, username: alice) in channel general said:\nfrom command" for message in messages)


async def test_blank_message_is_rejected(db: Database, settings: Settings) -> None:
    llm = FakeLLMService()
    service = _service(db, llm, settings)

    with pytest.raises(EmptyMessageError):
        await service.reply(context=DM_CONTEXT, message="   ")
    assert llm.requests == []


async def test_upload_reaches_the_model_and_is_marked_in_history(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("got it")
    service = _service(db, llm, settings)
    uploads: list[Any] = [
        SimpleAttachment("notes.txt", b"remember the milk", "text/plain"),
        SimpleAttachment("cat.png", _png_bytes(), "image/png"),
    ]

    await service.reply(context=DM_CONTEXT, message="look at these", uploads=uploads)

    request = llm.requests[0]
    assert "<attached_file" in request.user_prompt
    assert "remember the milk" in request.user_prompt
    assert "[attached image: cat.png]" in request.user_prompt
    assert [(image.mime_type, image.data) for image in request.images] == [("image/png", uploads[1]._data)]

    async with db.session() as repos:
        conversation = await repos.conversations.find_user(1)
        assert conversation is not None
        messages = await repos.messages.get_all(conversation.id)
        files = await repos.message_files.list_for_messages([message.id for message in messages])

    assert messages[0].content == "look at these\n\n[attached: notes.txt, cat.png]"
    assert files == {}


async def test_attachment_only_turn_is_allowed(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("it says hi")
    service = _service(db, llm, settings)

    result = await service.reply(
        context=DM_CONTEXT,
        message="",
        uploads=[SimpleAttachment("hi.txt", b"hi", "text/plain")],
    )

    assert result.text == "it says hi"
    assert '<attached_file name="hi.txt" chars="2">\nhi\n</attached_file>' in llm.requests[0].user_prompt
    assert llm.requests[0].images == []


class SimpleAttachment:
    def __init__(self, filename: str, data: bytes, content_type: str | None) -> None:
        self.filename = filename
        self._data = data
        self.content_type = content_type
        self.size = len(data)

    async def read(self) -> bytes:
        return self._data


def _png_bytes() -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color=(10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


async def test_llm_failure_raises_chat_unavailable(db: Database, settings: Settings) -> None:
    llm = FakeLLMService()
    llm.error = RuntimeError("upstream down")
    service = _service(db, llm, settings)

    with pytest.raises(ChatUnavailableError):
        await service.reply(context=DM_CONTEXT, message="hi")


async def test_empty_llm_response_saves_nothing(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("   ")
    service = _service(db, llm, settings)

    assert (await service.reply(context=DM_CONTEXT, message="hi")).text == ""

    async with db.session() as repos:
        conversation = await repos.conversations.find_user(1)
        assert conversation is not None
        assert await repos.messages.get_all(conversation.id) == []


async def test_retention_trims_the_conversation(db: Database, settings: Settings) -> None:
    settings.db.retention_count = 4
    llm = FakeLLMService("r1", "r2", "r3")
    service = _service(db, llm, settings)

    for message in ("m1", "m2", "m3"):
        await service.reply(context=DM_CONTEXT, message=message)

    async with db.session() as repos:
        conversation = await repos.conversations.find_user(1)
        assert conversation is not None
        messages = await repos.messages.get_all(conversation.id)

    assert [message.content for message in messages] == ["m2", "r2", "m3", "r3"]


async def test_history_clear_and_delete_last(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("r1", "r2")
    service = _service(db, llm, settings)

    assert await service.history(user_id=1) == []
    await service.reply(context=DM_CONTEXT, message="m1")
    await service.reply(context=DM_CONTEXT, message="m2")

    assert [message.content for message in await service.history(user_id=1)] == ["m1", "r1", "m2", "r2"]
    assert await service.delete_last(user_id=1) is True
    assert [message.content for message in await service.history(user_id=1)] == ["m1", "r1"]
    assert await service.clear(user_id=1) == 2
    assert await service.history(user_id=1) == []


async def test_save_failure_raises_chat_save_error(db: Database, monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    async def _boom(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(MessageRepository, "create", _boom)
    service = _service(db, FakeLLMService("hello"), settings)

    with pytest.raises(ChatSaveError):
        await service.reply(context=DM_CONTEXT, message="hi")


async def test_clear_and_delete_last_without_a_conversation(db: Database, settings: Settings) -> None:
    service = _service(db, FakeLLMService(), settings)

    assert await service.clear(user_id=99) == 0
    assert await service.delete_last(user_id=99) is False


async def test_memory_is_injected_for_the_user_conversation(db: Database, settings: Settings) -> None:
    await MemoryService(db).create(1, "likes cats")
    llm = FakeLLMService("hello alice")
    service = _service(db, llm, settings)

    await service.reply(context=DM_CONTEXT, message="hi")

    request = llm.requests[0]
    assert "likes cats" in request.user_prompt
    assert "<memory>" in request.user_prompt
    assert "<context>" in request.user_prompt
    assert request.context_messages is None
    assert llm.toolsets[0] is not None


async def test_memory_switch_off_stops_injection_and_memory_tools(db: Database, settings: Settings) -> None:
    await MemoryService(db).create(1, "likes cats")
    await UserSettingsService(db).update(1, UpdateUserSettings(memory_enabled=False))
    llm = FakeLLMService("hello alice")
    service = _service(db, llm, settings)

    await service.reply(context=DM_CONTEXT, message="hi")

    request = llm.requests[0]
    assert "likes cats" not in request.user_prompt
    assert isinstance(llm.toolsets[0], FileToolset)


async def test_guild_chat_does_not_use_memory(db: Database, settings: Settings) -> None:
    await MemoryService(db).create(7, "likes cats")
    llm = FakeLLMService("hello bob")
    service = _service(db, llm, settings)

    await service.reply(context=GUILD_CONTEXT, message="hi")

    request = llm.requests[0]
    assert "likes cats" not in request.user_prompt
    assert isinstance(llm.toolsets[0], FileToolset)
    assert request.search_enabled is True


async def test_context_messages_are_oldest_first(db: Database, settings: Settings) -> None:
    async with db.session() as repos:
        await repos.users.ensure(1)
        conversation = await repos.conversations.get_or_create_user(1)
        from songbird.db.models.chat.message import CreateMessage

        await repos.messages.create(
            CreateMessage(conversation_id=conversation.id, role=MessageRole.USER, content="one", author_id=1)
        )
        await repos.messages.create(CreateMessage(conversation_id=conversation.id, role=MessageRole.MODEL, content="two"))
    llm = FakeLLMService("reply")
    service = _service(db, llm, settings)

    await service.reply(context=DM_CONTEXT, message="three")

    context = llm.requests[0].context_messages
    assert context is not None
    assert [(message.role, message.content) for message in context] == [("user", "one"), ("model", "two")]


async def test_export_pairs_guild_messages_with_replies(db: Database, settings: Settings) -> None:
    service = _service(db, FakeLLMService("guild reply"), settings)
    await service.reply(context=GUILD_CONTEXT, message="guild question")
    await MemoryService(db).create(7, "likes tea")

    data = await service.export_data(user_id=7)

    assert data["version"] == 2
    assert data["guild_messages"][0]["message"]["content"].endswith("guild question")
    assert data["guild_messages"][0]["reply"] is not None
    assert data["guild_messages"][0]["reply"]["content"] == "guild reply"
    assert data["memories"][0]["content"] == "likes tea"


ATTACHED_SCRIPT = {"files": [{"filename": "script.py", "content": "print('hi')"}]}


async def test_attachments_are_saved_and_returned(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("Here you go.")
    llm.tool_calls = [("attach_files", ATTACHED_SCRIPT)]
    service = _service(db, llm, settings)

    result = await service.reply(context=DM_CONTEXT, message="write a script")

    assert result.text == "Here you go."
    assert [(file.filename, file.content) for file in result.attachments] == [("script.py", "print('hi')")]
    async with db.session() as repos:
        conversation = await repos.conversations.find_user(1)
        assert conversation is not None
        messages = await repos.messages.get_all(conversation.id)
        files = await repos.message_files.list_for_messages([messages[1].id])

    assert messages[1].content == "Here you go."
    assert [file.content for file in files[messages[1].id]] == ["print('hi')"]


async def test_empty_caption_is_replaced_when_files_are_attached(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("   ")
    llm.tool_calls = [("attach_files", ATTACHED_SCRIPT)]
    service = _service(db, llm, settings)

    result = await service.reply(context=DM_CONTEXT, message="write a script")

    assert result.text == "Attached: script.py"


async def test_duplicate_fence_is_removed_from_the_caption(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("Sure.\n\n```python\nprint('hi')\n```")
    llm.tool_calls = [("attach_files", ATTACHED_SCRIPT)]
    service = _service(db, llm, settings)

    result = await service.reply(context=DM_CONTEXT, message="write a script")

    assert result.text == "Sure."


async def test_history_replays_a_capped_file_preview(db: Database, settings: Settings) -> None:
    settings.llm.files_context_chars = 10
    llm = FakeLLMService("First.", "Second.")
    llm.tool_calls = [("attach_files", {"files": [{"filename": "notes.txt", "content": "x" * 50}]})]
    service = _service(db, llm, settings)

    await service.reply(context=DM_CONTEXT, message="write it")
    llm.tool_calls = []
    await service.reply(context=DM_CONTEXT, message="change it")

    context = llm.requests[1].context_messages
    assert context is not None
    previous = context[-1].content
    assert "[attached file: notes.txt, 50 chars]" in previous
    assert "x" * 10 in previous
    assert "x" * 11 not in previous
    assert "[truncated]" in previous


async def test_clearing_the_conversation_deletes_attachments(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("Here you go.")
    llm.tool_calls = [("attach_files", ATTACHED_SCRIPT)]
    service = _service(db, llm, settings)
    await service.reply(context=DM_CONTEXT, message="write a script")

    async with db.session() as repos:
        conversation = await repos.conversations.find_user(1)
        assert conversation is not None
        message = (await repos.messages.get_all(conversation.id))[1]

    await service.clear(user_id=1)

    async with db.session() as repos:
        assert await repos.message_files.list_for_messages([message.id]) == {}


async def test_export_includes_attachments(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("Here you go.")
    llm.tool_calls = [("attach_files", ATTACHED_SCRIPT)]
    service = _service(db, llm, settings)
    await service.reply(context=DM_CONTEXT, message="write a script")

    data = await service.export_data(user_id=1)

    assert data["version"] == 2
    assert data["conversation"][0]["files"] == []
    assert data["conversation"][1]["files"] == [{"filename": "script.py", "content": "print('hi')", "size_bytes": 11}]


async def test_fenced_attach_content_is_unwrapped_and_not_duplicated(db: Database, settings: Settings) -> None:
    llm = FakeLLMService("Sure.\n\n```python\nprint('hi')\n```")
    llm.tool_calls = [("attach_files", {"files": [{"filename": "script.py", "content": "```python\nprint('hi')\n```"}]})]
    service = _service(db, llm, settings)

    result = await service.reply(context=DM_CONTEXT, message="write a script")

    assert result.text == "Sure."
    assert [(file.filename, file.content) for file in result.attachments] == [("script.py", "print('hi')")]
