"""File tool: validation, filename safety, and the one-call limit."""

from songbird.services.file_tools import FileToolset


def _toolset(max_files: int = 3, max_chars: int = 1000) -> FileToolset:
    return FileToolset(max_files=max_files, max_chars=max_chars)


async def test_attach_files_records_and_reports_files() -> None:
    toolset = _toolset()

    result = await toolset.execute(
        "attach_files",
        {"files": [{"filename": "script.py", "content": "print('hi')"}]},
    )

    assert result["status"] == "attached"
    assert result["files"] == [{"filename": "script.py", "chars": 11}]
    assert "TL;DR" in result["next"]
    assert [(file.filename, file.content) for file in toolset.attachments] == [("script.py", "print('hi')")]


async def test_only_one_call_is_allowed_per_turn() -> None:
    toolset = _toolset()
    files = {"files": [{"filename": "a.txt", "content": "one"}]}
    await toolset.execute("attach_files", files)

    result = await toolset.execute("attach_files", {"files": [{"filename": "b.txt", "content": "two"}]})

    assert result["error"] == "attachment_limit"
    assert [file.filename for file in toolset.attachments] == ["a.txt"]


async def test_too_many_files_is_rejected_atomically() -> None:
    toolset = _toolset(max_files=2)
    files = [{"filename": f"{index}.txt", "content": "x"} for index in range(3)]

    result = await toolset.execute("attach_files", {"files": files})

    assert result["error"] == "too_many_files"
    assert toolset.attachments == []
    assert not toolset._called  # noqa: SLF001 - the retry must be allowed


async def test_total_size_is_capped() -> None:
    toolset = _toolset(max_chars=10)

    result = await toolset.execute(
        "attach_files",
        {"files": [{"filename": "a.txt", "content": "123456"}, {"filename": "b.txt", "content": "123456"}]},
    )

    assert result["error"] == "too_large"
    assert toolset.attachments == []


async def test_blank_content_is_rejected() -> None:
    toolset = _toolset()

    result = await toolset.execute("attach_files", {"files": [{"filename": "a.txt", "content": "   "}]})

    assert result["error"] == "empty_content"


async def test_empty_file_list_is_rejected() -> None:
    toolset = _toolset()

    assert (await toolset.execute("attach_files", {"files": []}))["error"] == "invalid_files"
    assert (await toolset.execute("attach_files", {}))["error"] == "invalid_files"


async def test_unknown_tool_is_rejected() -> None:
    assert (await _toolset().execute("save_memory", {}))["error"] == "unknown_tool"


async def test_filename_keeps_only_the_last_segment() -> None:
    toolset = _toolset()

    await toolset.execute(
        "attach_files",
        {"files": [{"filename": "../../etc/passwd", "content": "x"}, {"filename": "scripts\\run.sh", "content": "y"}]},
    )

    assert [file.filename for file in toolset.attachments] == ["passwd.txt", "run.sh"]


async def test_filename_strips_control_and_reserved_characters() -> None:
    toolset = _toolset()

    await toolset.execute("attach_files", {"files": [{"filename": 'a\x00b<c>:"|?*.md', "content": "x"}]})

    assert toolset.attachments[0].filename == "abc.md"


async def test_missing_extension_defaults_to_txt() -> None:
    toolset = _toolset()

    await toolset.execute("attach_files", {"files": [{"filename": "notes", "content": "x"}]})

    assert toolset.attachments[0].filename == "notes.txt"


async def test_traversal_names_fall_back_to_a_numbered_file() -> None:
    toolset = _toolset()

    await toolset.execute("attach_files", {"files": [{"filename": "..", "content": "x"}]})

    assert toolset.attachments[0].filename == "file1.txt"


async def test_duplicate_names_are_suffixed() -> None:
    toolset = _toolset()

    await toolset.execute(
        "attach_files",
        {"files": [{"filename": "notes.md", "content": "a"}, {"filename": "notes.md", "content": "b"}]},
    )

    assert [file.filename for file in toolset.attachments] == ["notes.md", "notes-2.md"]


def test_declaration_is_attach_files() -> None:
    assert [declaration.name for declaration in _toolset().declarations] == ["attach_files"]


async def test_fenced_content_is_unwrapped() -> None:
    toolset = _toolset()

    await toolset.execute(
        "attach_files",
        {"files": [{"filename": "script.py", "content": "```python\nprint('hi')\n```"}]},
    )

    assert toolset.attachments[0].content == "print('hi')"


async def test_a_fence_with_no_body_is_rejected() -> None:
    toolset = _toolset()

    result = await toolset.execute("attach_files", {"files": [{"filename": "a.txt", "content": "```\n\n```"}]})

    assert result["error"] == "empty_content"
