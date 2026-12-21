"""`/help`: registry-derived docs and Lawliet-style navigation."""

from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest
from discord.commands import MessageCommand, SlashCommand
from discord.ui import ActionRow, MediaGallery, Section, Select, TextDisplay

from songbird.cogs.base import BOTH_APPS
from songbird.cogs.bot import BotCog
from songbird.config import BotSettings
from songbird.ui.custom_components import ForwardButton
from songbird.ui.views.help import (
    CategoryMenuView,
    CommandMenuView,
    HelpView,
    build_docs,
    group_by_category,
    resolve,
)
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx
from tests.ui.fakes import FakeInteraction, as_interaction

pytestmark = pytest.mark.discord


class _FakeCog:
    def _get_overridden_method(self, _method: Any) -> None:
        return None

    async def cog_check(self, _ctx: Any) -> bool:
        return True


class ToolsCog(_FakeCog):
    pass


class LLMCog(_FakeCog):
    pass


class ManagementCog(_FakeCog):
    pass


class GamesCog(_FakeCog):
    pass


def _with_cog[C: (SlashCommand, MessageCommand)](cmd: C, cog: Any) -> C:
    # SlashCommand validates through the cog property setter; context menus hold a plain attribute.
    if isinstance(cmd, SlashCommand):
        cmd._cog = cog
    else:
        cmd.cog = cog
    return cmd


def _slash(
    cog: object,
    name: str = "convert",
    description: str = "Convert between currencies",
    options: bool = True,
    **command_kwargs: Any,
) -> SlashCommand:
    kwargs = {**BOTH_APPS, **command_kwargs}
    if options:

        async def with_options(ctx: Any, amount: float, target: str) -> None:
            pass

        cmd = SlashCommand(with_options, name=name, description=description, **kwargs)
    else:

        async def without_options(ctx: Any) -> None:
            pass

        cmd = SlashCommand(without_options, name=name, description=description, **kwargs)
    return _with_cog(cmd, cog)


def _message_command(cog: object, **command_kwargs: Any) -> MessageCommand:
    async def callback(ctx: Any, message: Any) -> None:
        pass

    cmd = MessageCommand(callback, name="Translate", **{**BOTH_APPS, **command_kwargs})
    return _with_cog(cmd, cog)


def _items(view: Any) -> Any:
    return view.children[0].items


def _subtitle(view: Any) -> str:
    """The `-#` summary under the panel header."""
    return cast(str, _items(view)[0].items[1].content)


def _link_row(view: Any) -> Any:
    return next(
        item for item in _items(view) if isinstance(item, ActionRow) and getattr(item.children[0], "label", None) == "Add App"
    )


def _category_sections(view: Any) -> list[Any]:
    """The category rows, told apart from the header by their forward button."""
    return [item for item in _items(view) if isinstance(item, Section) and isinstance(item.accessory, ForwardButton)]


def _jump_select(view: Any) -> Any:
    return next(item.children[0] for item in _items(view) if isinstance(item, ActionRow) and isinstance(item.children[0], Select))


def _body(view: Any) -> str:
    """The content display a detail panel renders below its header."""
    return next(item.content for item in _items(view)[1:] if isinstance(item, TextDisplay))


def _bot(banner: str | None = "https://example.com/banner.png") -> Any:
    return SimpleNamespace(
        user=SimpleNamespace(id=123),
        app_info=SimpleNamespace(bot_public=True),
        settings=SimpleNamespace(
            bot=BotSettings(source_code_url="https://github.com/lexxieblack/songbird", help_banner_url=banner)
        ),
    )


def test_build_docs_derives_usage_and_options_from_registry() -> None:
    docs = build_docs([_slash(ToolsCog())])

    doc = docs[0]
    assert doc.label == "/convert"
    assert doc.emoji == "💱"
    assert doc.category.label == "Tools"
    assert doc.usage == "`/convert <amount> <target>`"
    assert doc.options == [
        "- `amount` (number, required) — No description provided",
        "- `target` (string, required) — No description provided",
    ]


def test_build_docs_marks_optional_options() -> None:
    async def callback(ctx: Any, amount: float, target: str = "en") -> None:
        pass

    cmd = SlashCommand(callback, name="convert", description="Convert")
    _with_cog(cmd, ToolsCog())

    assert build_docs([cmd])[0].usage == "`/convert <amount> [target]`"


def test_build_docs_describes_message_commands() -> None:
    doc = build_docs([_message_command(ToolsCog())])[0]

    assert doc.label == "Translate (message menu)"
    assert doc.emoji == "🌍"
    assert doc.usage == "Right-click a message → **Apps** → **Translate**"
    assert doc.category.label == "Tools"


def test_build_docs_adds_notes_and_examples() -> None:
    doc = build_docs([_slash(ToolsCog(), name="wolfram", description="Query Wolfram Alpha", options=False)])[0]

    assert doc.emoji == "🐺"
    assert doc.examples == ["/wolfram query:integrate x^2 dx"]
    assert doc.notes is None

    chat = build_docs([_slash(LLMCog(), name="chat", description="Chat", options=False)])[0]
    assert chat.notes is not None
    assert "/user-settings" in chat.notes


def test_build_docs_uses_the_games_category() -> None:
    doc = build_docs([_slash(GamesCog(), name="games", description="Games hub", options=False)])[0]

    assert doc.category.label == "Games"
    assert doc.emoji == "🎮"
    assert doc.notes is not None and "/games hub" in doc.notes


def test_build_docs_falls_back_to_the_category_emoji() -> None:
    doc = build_docs([_slash(ToolsCog(), name="ban-user", description="Ban a user", options=False)])[0]

    assert doc.emoji == "🛠️"


def test_build_docs_marks_integration_types() -> None:
    server = _slash(
        ToolsCog(),
        name="blackwall",
        description="Arm the channel",
        options=False,
        contexts={discord.InteractionContextType.guild},
        integration_types={discord.IntegrationType.guild_install},
    )
    personal = _slash(
        ToolsCog(),
        name="user-settings",
        description="Personal settings",
        options=False,
        integration_types={discord.IntegrationType.user_install},
    )
    both = _slash(ToolsCog(), name="ping", description="Ping", options=False)

    assert [doc.integrations for doc in build_docs([server, personal, both])] == [
        {discord.IntegrationType.guild_install},
        {discord.IntegrationType.user_install},
        {
            discord.IntegrationType.guild_install,
            discord.IntegrationType.user_install,
        },
    ]


def test_group_by_category_keeps_registry_order() -> None:
    docs = build_docs(
        [
            _slash(ToolsCog(), name="ping", description="Ping", options=False),
            _slash(LLMCog(), name="chat", description="Chat", options=False),
        ]
    )

    groups = group_by_category(docs)

    assert [group.category.label for group in groups] == ["Tools", "LLM"]
    assert [len(group.docs) for group in groups] == [1, 1]


def test_build_docs_omits_owner_only_cogs() -> None:
    docs = build_docs(
        [
            _slash(ManagementCog(), name="ban-user", description="Ban a user", options=False),
            _slash(ToolsCog(), name="ping", description="Ping", options=False),
        ]
    )

    assert [doc.name for doc in docs] == ["ping"]


async def test_root_view_lists_one_section_per_category() -> None:
    docs = build_docs(
        [
            _slash(ToolsCog(), name="ping", description="Ping", options=False),
            _slash(LLMCog(), name="chat", description="Chat", options=False),
        ]
    )

    view = HelpView(_bot(), docs)

    assert "2 commands" in _subtitle(view)
    assert any(isinstance(item, MediaGallery) for item in _items(view))
    assert [button.label for button in _link_row(view).children] == ["Add App", "Source", "Issues", "Privacy", "Terms"]
    categories = _category_sections(view)
    assert [section.items[0].content.split("\n")[0] for section in categories] == ["🛠️ **Tools**", "🤖 **LLM**"]
    assert all(isinstance(category.accessory, ForwardButton) for category in categories)


async def test_root_view_skips_the_banner_when_unset() -> None:
    view = HelpView(_bot(banner=None), build_docs([_slash(ToolsCog(), name="ping", description="Ping", options=False)]))

    assert not any(isinstance(item, MediaGallery) for item in _items(view))
    assert [button.label for button in _link_row(view).children] == ["Add App", "Source", "Issues", "Privacy", "Terms"]


async def test_root_forward_button_opens_category_view() -> None:
    view = HelpView(_bot(), build_docs([_slash(ToolsCog(), name="ping", description="Ping", options=False)]))
    interaction = FakeInteraction()

    await _category_sections(view)[0].accessory.callback(as_interaction(interaction))

    edited = interaction.response.edits[0]["view"]
    assert isinstance(edited, CategoryMenuView)
    assert "🛠️ Tools" in _subtitle(edited)


async def test_category_view_lists_commands_and_jump_select() -> None:
    docs = build_docs(
        [
            _slash(ToolsCog(), name="ping", description="Ping the bot", options=False),
            _slash(LLMCog(), name="chat", description="Chat with Songbird", options=False),
        ]
    )
    view = HelpView(_bot(), docs)

    tools = view.category_views["Tools"]
    assert [section.items[0].content for section in _category_sections(tools)] == ["🏓 **/ping** 🏰 👤\n-# Ping the bot"]
    assert isinstance(_items(tools)[-1], TextDisplay)
    assert _items(tools)[-1].content == "-# 🏰 Server app · 👤 Personal app · both badges = both"

    options = _jump_select(tools).options
    assert [option.label for option in options] == ["Tools", "LLM"]
    assert [option.default for option in options] == [True, False]


async def test_category_view_renders_single_integration_badges() -> None:
    docs = build_docs(
        [
            _slash(
                ToolsCog(),
                name="blackwall",
                description="Arm the channel",
                options=False,
                contexts={discord.InteractionContextType.guild},
                integration_types={discord.IntegrationType.guild_install},
            ),
            _slash(
                ToolsCog(),
                name="user-settings",
                description="Your settings",
                options=False,
                integration_types={discord.IntegrationType.user_install},
            ),
        ]
    )
    tools = HelpView(_bot(), docs).category_views["Tools"]

    assert [section.items[0].content for section in _category_sections(tools)] == [
        "🛡️ **/blackwall** 🏰\n-# Arm the channel",
        "👤 **/user-settings** 👤\n-# Your settings",
    ]


async def test_category_select_jumps_to_another_category() -> None:
    docs = build_docs(
        [
            _slash(ToolsCog(), name="ping", description="Ping", options=False),
            _slash(LLMCog(), name="chat", description="Chat", options=False),
        ]
    )
    root = HelpView(_bot(), docs)
    select = _jump_select(root.category_views["Tools"])
    interaction = FakeInteraction()

    select._selected_values = ["LLM"]
    select._interaction = SimpleNamespace(data={"values": ["LLM"]})
    await select.callback(as_interaction(interaction))

    edited = interaction.response.edits[0]["view"]
    assert isinstance(edited, CategoryMenuView)
    assert "🤖 LLM" in _subtitle(edited)


async def test_category_back_button_returns_to_root() -> None:
    root = HelpView(_bot(), build_docs([_slash(ToolsCog(), name="ping", description="Ping", options=False)]))
    interaction = FakeInteraction()

    await _items(root.category_views["Tools"])[0].accessory.callback(as_interaction(interaction))

    assert interaction.response.edits[0]["view"] is root


async def test_command_detail_renders_usage_options_examples_and_notes() -> None:
    docs = build_docs([_slash(ToolsCog(), name="convert", description="Convert currencies")])
    doc = docs[0]

    view = CommandMenuView(doc, HelpView(_bot(), docs))
    body = _body(view)

    assert body.startswith("## 💱 /convert")
    assert "### Availability\n🏰 Server app · 👤 Personal app" in body
    assert "### Usage\n`/convert <amount> <target>`" in body
    assert "### Options" in body
    assert "### Examples\n- /convert amount:100 from:USD to:EUR" in body


async def test_command_back_button_returns_to_category() -> None:
    docs = build_docs([_slash(ToolsCog(), name="ping", description="Ping", options=False)])
    root = HelpView(_bot(), docs)
    category = root.category_views["Tools"]
    detail = CommandMenuView(docs[0], category)
    interaction = FakeInteraction()

    await _items(detail)[0].accessory.callback(as_interaction(interaction))

    assert interaction.response.edits[0]["view"] is category


async def test_resolve_accepts_commands_labels_and_categories() -> None:
    docs = build_docs(
        [
            _slash(ToolsCog(), name="ping", description="Ping", options=False),
            _slash(LLMCog(), name="chat", description="Chat", options=False),
        ]
    )

    assert isinstance(resolve(_bot(), docs, "ping"), CommandMenuView)
    assert isinstance(resolve(_bot(), docs, "/ping"), CommandMenuView)
    assert isinstance(resolve(_bot(), docs, "tools"), CategoryMenuView)
    assert resolve(_bot(), docs, "nope") is None


async def test_resolve_disambiguates_slash_and_message_menu() -> None:
    docs = build_docs(
        [
            _slash(ToolsCog(), name="translate", description="Translate", options=False),
            _message_command(ToolsCog()),
        ]
    )

    slash = resolve(_bot(), docs, "translate")
    message = resolve(_bot(), docs, "Translate")
    label = resolve(_bot(), docs, "/translate")

    assert isinstance(slash, CommandMenuView) and slash.doc.label == "/translate"
    assert isinstance(message, CommandMenuView) and "message menu" in message.doc.label
    assert isinstance(label, CommandMenuView) and label.doc.label == "/translate"


async def test_category_select_ignores_other_users() -> None:
    root = HelpView(_bot(), build_docs([_slash(ToolsCog(), name="ping", description="Ping", options=False)]))
    select = _jump_select(root.category_views["Tools"])
    interaction = FakeInteraction(permitted=False)

    select._selected_values = ["Tools"]
    select._interaction = SimpleNamespace(data={"values": ["Tools"]})
    await select.callback(as_interaction(interaction))

    assert interaction.response.edits == []


def _populate(bot: Any, command: SlashCommand) -> None:
    bot.application_commands = [command]


async def test_help_responds_ephemerally_with_root_menu(fake_bot: Any, fake_ctx: Any) -> None:
    _populate(fake_bot, _slash(ToolsCog(), name="ping", description="Ping", options=False))
    cog = BotCog(fake_bot)
    ctx = cast(FakeCtx, fake_ctx)

    await invoke(cog, "help", fake_ctx, query=None)

    call = ctx.respond_calls[0]
    assert isinstance(call["view"], HelpView)
    assert call["ephemeral"] is True


async def test_help_opens_a_command_directly(fake_bot: Any, fake_ctx: Any) -> None:
    _populate(fake_bot, _slash(ToolsCog(), name="ping", description="Ping", options=False))
    cog = BotCog(fake_bot)

    await invoke(cog, "help", fake_ctx, query="ping")

    assert isinstance(cast(FakeCtx, fake_ctx).respond_calls[0]["view"], CommandMenuView)


async def test_help_rejects_unknown_query(fake_bot: Any, fake_ctx: Any) -> None:
    _populate(fake_bot, _slash(ToolsCog(), name="ping", description="Ping", options=False))
    cog = BotCog(fake_bot)
    ctx = cast(FakeCtx, fake_ctx)

    await invoke(cog, "help", fake_ctx, query="nope")

    call = ctx.respond_calls[0]
    assert call["args"] == ("No command or category matches that.",)
    assert call["ephemeral"] is True
