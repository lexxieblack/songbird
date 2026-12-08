"""Recording fake for discord.Interaction, plus helpers for asserting on designer panels."""

from types import SimpleNamespace
from typing import Any, cast

import discord
from discord.ui import ActionRow, Button, Section


class FakeResponse:
    def __init__(self) -> None:
        self.defer_calls: list[dict[str, Any]] = []
        self.messages: list[dict[str, Any]] = []
        self.modals: list[object] = []
        self.edits: list[dict[str, Any]] = []

    async def defer(self, **kwargs: Any) -> None:
        self.defer_calls.append(kwargs)

    async def send_message(self, *args: Any, **kwargs: Any) -> None:
        self.messages.append({"args": args, **kwargs})

    async def send_modal(self, modal: object) -> None:
        self.modals.append(modal)

    async def edit_message(self, **kwargs: Any) -> None:
        self.edits.append(kwargs)


class FakeFollowup:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.deleted_ids: list[int] = []

    async def send(self, *args: Any, **kwargs: Any) -> None:
        self.messages.append({"args": args, **kwargs})

    async def delete_message(self, message_id: int) -> None:
        self.deleted_ids.append(message_id)


class FakeInteraction:
    """Duck-types the interaction surface: response, followup, client and message."""

    def __init__(self, user_id: int = 7, permitted: bool = True, delete_forbidden: bool = False) -> None:
        self.user = SimpleNamespace(id=user_id, name="tester")
        # can_interact compares the clicker against the interaction's original user.
        author_id = user_id if permitted else user_id + 1
        self.message = SimpleNamespace(
            id=100,
            interaction_metadata=SimpleNamespace(user=SimpleNamespace(id=author_id)),
            interaction=SimpleNamespace(user=SimpleNamespace(id=author_id)),
            flags=discord.MessageFlags(),
            delete=self._forbidden_delete if delete_forbidden else self._delete_message,
        )
        self.original = SimpleNamespace(id=100)
        self.response = FakeResponse()
        self.followup = FakeFollowup()
        self.client = SimpleNamespace(get_channel=lambda _channel_id: None)
        self.deleted_original = False
        self.deleted_message = False
        self.edit_original: list[dict[str, Any]] = []
        self.respond_calls: list[dict[str, Any]] = []

    async def _delete_message(self) -> None:
        self.deleted_message = True

    async def _forbidden_delete(self) -> None:
        raise discord.Forbidden(cast(Any, SimpleNamespace(status=403, reason="Forbidden")), "Missing Access")

    async def original_response(self) -> SimpleNamespace:
        return self.original

    async def delete_original_response(self) -> None:
        self.deleted_original = True

    async def edit_original_response(self, **kwargs: Any) -> None:
        self.edit_original.append(kwargs)

    async def respond(self, *args: Any, **kwargs: Any) -> None:
        self.respond_calls.append({"args": args, **kwargs})


def as_interaction(fake: FakeInteraction) -> discord.Interaction:
    return cast(discord.Interaction, fake)


def container_of(view: object) -> Any:
    """The container every panel here puts first in its DesignerView."""
    return cast(Any, view).children[0]


def select_after(view: object, label: str) -> Any:
    """The select in the row under a `**Label**` display."""
    items = container_of(view).items
    index = next(index for index, item in enumerate(items) if getattr(item, "content", "").startswith(f"**{label}**"))
    return items[index + 1].children[0]


def toggle_in(view: object, label: str) -> Any:
    """The toggle button of the section titled `**Label**`."""
    return next(
        item.accessory
        for item in container_of(view).items
        if isinstance(item, Section) and getattr(item.items[0], "content", "").startswith(f"**{label}**")
    )


def button_in(view: object, label: str) -> Any:
    """The first button whose label starts with `label`, in a row or a section accessory."""
    for item in container_of(view).items:
        if isinstance(item, ActionRow):
            for child in item.children:
                if isinstance(child, Button) and (child.label or "").startswith(label):
                    return child
        accessory = getattr(item, "accessory", None)
        if isinstance(accessory, Button) and (accessory.label or "").startswith(label):
            return accessory
    raise AssertionError(f"No button labelled {label!r}")


def confirm_button(view: object) -> Any:
    """The confirm button of a `ConfirmView`."""
    row = next(item for item in container_of(view).items if isinstance(item, ActionRow))
    return row.children[0]


def header_subtitle(view: object) -> str:
    """The subtitle line `generate_container` puts under a panel's title."""
    header = cast(Any, container_of(view)).items[0]
    return cast(str, cast(Any, header).items[1].content)


async def noop(*_args: Any) -> None:
    """Callback stub for a panel that requires one but never calls it in the test."""
    return None
