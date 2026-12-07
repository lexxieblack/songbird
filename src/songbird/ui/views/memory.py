from collections.abc import Awaitable, Callable
from typing import Any

from discord import ButtonStyle, Interaction
from discord.ui import ActionRow, Button, DesignerView, Section, TextDisplay, View

from songbird.db.models.chat.user_memory import UserMemory
from songbird.services.memory import MEMORY_LIMIT, MemoryService
from songbird.ui.custom_components import CallbackButton, ConfirmView, generate_container
from songbird.ui.modals.memory import MemoryEditModal
from songbird.utils.permissions import can_interact

_PAGE_SIZE = 5


class MemoryListView(DesignerView):
    def __init__(
        self,
        memories: list[UserMemory],
        page: int,
        *,
        on_page: Callable[[Interaction, int], Awaitable[None]],
        on_edit: Callable[[Interaction, int], Awaitable[None]],
        on_add: Callable[[Interaction], Awaitable[None]],
        on_forget_all: Callable[[Interaction], Awaitable[None]],
        on_back: Callable[[Interaction], Awaitable[None]],
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=300)
        total_pages = max(1, (len(memories) + _PAGE_SIZE - 1) // _PAGE_SIZE)
        page = min(max(1, page), total_pages)
        start = (page - 1) * _PAGE_SIZE
        visible = memories[start : start + _PAGE_SIZE]

        components: list[Any] = []
        if not memories:
            components.append(TextDisplay("-# No memories yet. Songbird saves facts when they matter, or add one below."))
        else:
            for memory in visible:
                source = "You" if memory.source.value == "user" else "Songbird"

                async def edit_one(interaction: Interaction, memory_id: int = memory.id) -> None:
                    await on_edit(interaction, memory_id)

                components.append(
                    Section(
                        TextDisplay(f"**{memory.content}**\n-# {source} · {memory.updated_at.strftime('%d %b %Y')}"),
                        accessory=CallbackButton("Edit", edit_one),
                    )
                )

        if total_pages > 1:
            components.append(
                ActionRow(
                    CallbackButton("Previous", lambda interaction: on_page(interaction, page - 1)),
                    CallbackButton("Next", lambda interaction: on_page(interaction, page + 1)),
                    Button(label=f"Page {page} of {total_pages}", style=ButtonStyle.secondary, disabled=True),
                )
            )

        components.append(
            ActionRow(
                CallbackButton("Add memory", on_add, style=ButtonStyle.success),
                CallbackButton("Forget all", on_forget_all, style=ButtonStyle.danger),
                CallbackButton("Back", on_back),
            )
        )

        self.add_item(
            generate_container(
                title="## Memories",
                subtitle=f"-# {len(memories)} of {MEMORY_LIMIT} · Page {page} of {total_pages}",
                components=components,
                delete_author_id=author_id,
            )
        )


class MemoryEditorView(DesignerView):
    def __init__(
        self,
        memory: UserMemory,
        memory_service: MemoryService,
        *,
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=180)
        self.memory = memory
        self.memory_service = memory_service

        async def edit(interaction: Interaction) -> None:
            async def submit(modal_interaction: Interaction, content: str) -> None:
                try:
                    await memory_service.update(memory.id, memory.user_id, content)
                except Exception:
                    await modal_interaction.response.send_message("Failed to update that memory.", ephemeral=True)
                    return
                await modal_interaction.response.send_message("Memory updated.", ephemeral=True)

            await interaction.response.send_modal(MemoryEditModal(memory.content, submit))

        async def forget(interaction: Interaction) -> None:
            async def confirm(confirm_interaction: Interaction) -> None:
                await confirm_interaction.response.defer()
                try:
                    deleted = await memory_service.delete(memory.id, memory.user_id)
                except Exception:
                    await confirm_interaction.followup.send("Failed to forget that memory.", ephemeral=True)
                    return
                if not deleted:
                    await confirm_interaction.followup.send("That memory no longer exists.", ephemeral=True)
                    return
                await confirm_interaction.edit_original_response(view=_success_view("Memory forgotten"))

            async def cancel(cancel_interaction: Interaction) -> None:
                await cancel_interaction.response.edit_message(view=self)

            await interaction.response.edit_message(
                view=ConfirmView(
                    prompt="### Forget this memory?",
                    subtitle=memory.content,
                    confirm_callback=confirm,
                    cancel_callback=cancel,
                    confirm_label="Forget",
                )
            )

        self.add_item(
            generate_container(
                title="## Memory",
                subtitle=f"-# Saved {memory.updated_at.strftime('%d %b %Y')}",
                components=[
                    TextDisplay(memory.content),
                    ActionRow(
                        CallbackButton("Edit", edit, author_id=author_id),
                        CallbackButton("Forget", forget, style=ButtonStyle.danger, author_id=author_id),
                    ),
                ],
                delete_author_id=author_id,
            )
        )


class _OpenMemoryButton(Button[Any]):
    def __init__(self, memory_id: int, user_id: int, memory_service: MemoryService) -> None:
        super().__init__(emoji="🧠", style=ButtonStyle.secondary)
        self._memory_id = memory_id
        self._user_id = user_id
        self._memory_service = memory_service

    async def callback(self, interaction: Interaction) -> None:
        if not await can_interact(interaction, self._user_id):
            return
        memory = await self._memory_service.find(self._memory_id, self._user_id)
        if memory is None:
            await interaction.response.send_message("That memory no longer exists.", ephemeral=True)
            return
        await interaction.response.send_message(
            view=MemoryEditorView(memory, self._memory_service, author_id=self._user_id),
            ephemeral=True,
        )


class MemoryButtonView(View):
    """The owner-only button that rides on a reply where a memory was saved."""

    def __init__(self, memory_id: int, user_id: int, memory_service: MemoryService) -> None:
        super().__init__(timeout=180)
        self.add_item(_OpenMemoryButton(memory_id, user_id, memory_service))


def _success_view(title: str) -> DesignerView:
    view = DesignerView(timeout=60)
    view.add_item(generate_container(title=f"## {title}", components=[]))
    return view
