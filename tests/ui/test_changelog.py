"""`/changelog` panel: version select, paging, and defaults."""

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from discord.ui import ActionRow, Button, Select, TextDisplay

from songbird.changelog import ChangelogEntry, paginate_markdown
from songbird.ui.views.changelog import ChangelogView
from tests.ui.fakes import FakeInteraction, as_interaction, container_of, header_subtitle

pytestmark = pytest.mark.discord


def _entry(version: str, body: str = "Notes", day: int = 1) -> ChangelogEntry:
    return ChangelogEntry(version=version, released=date(2026, 12, day), body=body)


def _select(view: ChangelogView) -> Any:
    return next(
        child
        for item in container_of(view).items
        if isinstance(item, ActionRow)
        for child in item.children
        if isinstance(child, Select)
    )


def _text(view: ChangelogView) -> str:
    return next(item.content for item in container_of(view).items if isinstance(item, TextDisplay))


def _page_buttons(view: ChangelogView) -> list[Any]:
    rows = [
        item
        for item in container_of(view).items
        if isinstance(item, ActionRow) and all(isinstance(child, Button) for child in item.children)
    ]
    return list(rows[0].children) if rows else []


def _choose(select: Any, version: str) -> None:
    select._selected_values = [version]
    select._interaction = SimpleNamespace(data={"values": [version]})


async def test_view_defaults_to_the_newest_version() -> None:
    entries = [_entry("4.1.0", "Newest notes", day=2), _entry("4.0.0", "Older notes")]

    view = ChangelogView(entries, author_id=7)

    select = _select(view)
    assert [option.value for option in select.options] == ["4.1.0", "4.0.0"]
    assert [option.default for option in select.options] == [True, False]
    assert _text(view) == "Newest notes"
    assert "v4.1.0" in header_subtitle(view)
    assert "Released 2026-12-02" in header_subtitle(view)
    assert _page_buttons(view) == []


async def test_view_unwraps_an_unknown_selected_version() -> None:
    view = ChangelogView([_entry("4.1.0"), _entry("4.0.0")], selected="9.9.9", author_id=7)

    assert _select(view).options[0].default is True
    assert "v4.1.0" in header_subtitle(view)


async def test_view_caps_the_selector_at_the_newest_25_versions() -> None:
    entries = [_entry(f"4.{index}.0", f"Notes {index}") for index in range(30, 0, -1)]

    view = ChangelogView(entries, author_id=7)

    options = _select(view).options
    assert [option.value for option in options] == [entry.version for entry in entries[:25]]
    assert "v4.30.0" in header_subtitle(view)


async def test_selecting_a_version_switches_the_notes_and_resets_the_page() -> None:
    long_body = "\n\n".join(f"Block {index} " + "x" * 900 for index in range(5))
    entries = [_entry("4.1.0", "Newest notes", day=2), _entry("4.0.0", long_body)]
    view = ChangelogView(entries, selected="4.0.0", page=1, author_id=7)
    assert "Page 2 of" in header_subtitle(view)
    select = _select(view)
    _choose(select, "4.1.0")
    interaction = FakeInteraction()

    await select.callback(as_interaction(interaction))

    edited = interaction.response.edits[0]["view"]
    assert isinstance(edited, ChangelogView)
    assert _select(edited).options[0].default is True
    assert _text(edited) == "Newest notes"
    assert "Page" not in header_subtitle(edited)


async def test_long_notes_show_paging_controls_only_when_needed() -> None:
    body = "\n\n".join(f"Block {index} " + "x" * 900 for index in range(5))
    page_count = len(paginate_markdown(body))
    assert page_count > 1

    view = ChangelogView([_entry("4.0.0", body)], author_id=7)

    assert f"Page 1 of {page_count}" in header_subtitle(view)
    previous, next_page = _page_buttons(view)
    assert previous.label == "Previous"
    assert previous.disabled is True
    assert next_page.label == "Next"
    assert next_page.disabled is False
    assert len(_text(view)) <= 3500

    interaction = FakeInteraction()
    await next_page.callback(as_interaction(interaction))
    edited = interaction.response.edits[0]["view"]
    assert isinstance(edited, ChangelogView)
    assert f"Page 2 of {page_count}" in header_subtitle(edited)
    previous, next_page = _page_buttons(edited)
    assert previous.disabled is False
    assert next_page.disabled is (page_count == 2)

    back = FakeInteraction()
    await previous.callback(as_interaction(back))
    returned = back.response.edits[0]["view"]
    assert isinstance(returned, ChangelogView)
    assert f"Page 1 of {page_count}" in header_subtitle(returned)
    assert _page_buttons(returned)[0].disabled is True


async def test_panel_ignores_interactions_from_other_users() -> None:
    view = ChangelogView([_entry("4.1.0")], author_id=7)
    interaction = FakeInteraction(user_id=8)

    await _select(view).callback(as_interaction(interaction))

    assert interaction.response.edits == []
    assert interaction.response.messages[0]["ephemeral"] is True
