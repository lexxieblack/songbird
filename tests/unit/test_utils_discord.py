from types import SimpleNamespace
from typing import Any, cast

from songbird.utils.discord import create_file_text, existing_channel_id, existing_channel_ids, existing_roles


def test_create_file_text_uses_the_default_name() -> None:
    file = create_file_text("hello")

    assert file.filename == "file.txt"


def test_create_file_text_uses_a_custom_name_and_utf8_content() -> None:
    file = create_file_text("héllo ❌", "note.md")
    fp = file.fp

    assert file.filename == "note.md"
    assert fp is not None
    assert fp.read() == "héllo ❌".encode()


def test_existing_helpers_drop_deleted_channels_and_roles() -> None:
    guild = cast(
        Any,
        SimpleNamespace(
            get_channel=lambda channel_id: SimpleNamespace(id=channel_id) if channel_id == 1 else None,
            get_channel_or_thread=lambda _channel_id: None,
            get_role=lambda role_id: SimpleNamespace(id=role_id) if role_id == 9 else None,
        ),
    )

    assert existing_channel_ids(guild, [1, 2]) == [1]
    assert existing_channel_id(guild, 1) == 1
    assert existing_channel_id(guild, 2) is None
    assert existing_channel_id(guild, None) is None
    assert [role.id for role in existing_roles(guild, [9, 10])] == [9]


def test_existing_channel_ids_keeps_a_thread_resolved_by_get_channel_or_thread() -> None:
    guild = cast(
        Any,
        SimpleNamespace(
            get_channel=lambda _channel_id: None,
            get_channel_or_thread=lambda channel_id: SimpleNamespace(id=channel_id) if channel_id == 3 else None,
        ),
    )

    assert existing_channel_ids(guild, [3, 4]) == [3]
