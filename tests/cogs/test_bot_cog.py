"""`/help`, `/changelog`, `/about` and `/feedback` user-visible behaviour."""

from datetime import date
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock

import discord
import pytest

from songbird import __version__
from songbird.bot import SongbirdBot
from songbird.changelog import ChangelogEntry
from songbird.cogs.bot import BotCog
from songbird.ui.modals.feedback import FeedbackModal
from songbird.ui.views.about import AboutView
from songbird.ui.views.changelog import ChangelogView
from songbird.ui.views.help import HelpView
from songbird.ui.views.support import SupportView
from tests.cogs._support import invoke
from tests.support.discord import FakeCtx

pytestmark = pytest.mark.discord


def _fake(ctx: discord.ApplicationContext) -> FakeCtx:
    return cast(FakeCtx, ctx)


def _services(bot: SongbirdBot) -> Any:
    return cast(Any, bot.services)


@pytest.fixture
def cog(fake_bot: SongbirdBot) -> BotCog:
    return BotCog(fake_bot)


@pytest.mark.parametrize(
    ("command", "kwargs", "view_cls"),
    [
        ("help", {"query": None}, HelpView),
        ("changelog", {}, ChangelogView),
        ("about", {}, AboutView),
        ("support", {}, SupportView),
    ],
)
async def test_help_commands_respond_with_their_view(
    cog: BotCog,
    fake_ctx: discord.ApplicationContext,
    command: str,
    kwargs: dict[str, Any],
    view_cls: type[object],
) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, command, fake_ctx, **kwargs)

    assert len(ctx.respond_calls) == 1
    call = ctx.respond_calls[0]
    assert isinstance(call["view"], view_cls)
    allowed_mentions = call["allowed_mentions"]
    assert isinstance(allowed_mentions, discord.AllowedMentions)
    assert allowed_mentions.everyone is False


async def test_changelog_command_is_ephemeral(
    cog: BotCog,
    fake_ctx: discord.ApplicationContext,
) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "changelog", fake_ctx)

    call = ctx.respond_calls[0]
    assert isinstance(call["view"], ChangelogView)
    assert call["ephemeral"] is True


def test_changelog_does_not_warn_when_the_current_version_is_listed(
    monkeypatch: pytest.MonkeyPatch,
    fake_bot: SongbirdBot,
) -> None:
    monkeypatch.setattr(
        "songbird.cogs.bot.load_changelog",
        lambda: (ChangelogEntry(version=__version__, released=date(2026, 12, 18), body="Notes"),),
    )
    logger = MagicMock()
    monkeypatch.setattr("songbird.cogs.base.logger", logger)

    BotCog(fake_bot)

    logger.bind.return_value.warning.assert_not_called()


def test_changelog_warns_when_the_current_version_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    fake_bot: SongbirdBot,
) -> None:
    monkeypatch.setattr(
        "songbird.cogs.bot.load_changelog",
        lambda: (ChangelogEntry(version="9.9.9", released=date(2026, 12, 18), body="Notes"),),
    )
    logger = MagicMock()
    monkeypatch.setattr("songbird.cogs.base.logger", logger)

    BotCog(fake_bot)

    logger.bind.return_value.warning.assert_called_once_with("Current version missing from changelog", version=__version__)


async def test_help_with_an_unknown_query_reports_no_match(
    cog: BotCog,
    fake_bot: SongbirdBot,
    fake_ctx: discord.ApplicationContext,
) -> None:
    cast(Any, fake_bot).application_commands = []
    ctx = _fake(fake_ctx)

    await invoke(cog, "help", fake_ctx, query="nonexistent")

    assert ctx.respond_calls[0]["args"] == ("No command or category matches that.",)
    assert ctx.respond_calls[0]["ephemeral"] is True


async def test_help_autocomplete_caps_choices_at_25(cog: BotCog, fake_bot: SongbirdBot) -> None:
    async def callback(self: object, ctx: discord.ApplicationContext) -> None: ...

    commands = []
    for index in range(40):
        command = discord.SlashCommand(callback, name=f"command-{index}", description=f"Command {index}")
        command.cog = object()
        commands.append(command)
    cast(Any, fake_bot).application_commands = commands
    ctx = cast(
        discord.commands.AutocompleteContext,
        SimpleNamespace(value="", interaction=SimpleNamespace(guild=None)),
    )

    choices = await cog.help_autocomplete(ctx)

    assert len(choices) == 25


async def test_feedback_disabled_when_no_channel(cog: BotCog, fake_ctx: discord.ApplicationContext) -> None:
    ctx = _fake(fake_ctx)

    await invoke(cog, "feedback", fake_ctx)

    assert ctx.respond_calls[0]["args"] == ("Feedback is disabled.",)
    assert ctx.respond_calls[0]["ephemeral"] is True


async def test_feedback_opens_modal(cog: BotCog, fake_bot: SongbirdBot, fake_ctx: discord.ApplicationContext) -> None:
    fake_bot.settings.bot.feedback_channel_id = 123
    ctx = _fake(fake_ctx)

    await invoke(cog, "feedback", fake_ctx)

    method, kwargs = ctx.response.calls[0]
    assert method == "send_modal"
    assert isinstance(kwargs["modal"], FeedbackModal)


async def test_feedback_reports_modal_failure(cog: BotCog, fake_bot: SongbirdBot, fake_ctx: discord.ApplicationContext) -> None:
    fake_bot.settings.bot.feedback_channel_id = 123
    ctx = _fake(fake_ctx)

    async def failing_send_modal(**_kwargs: object) -> None:
        raise RuntimeError("interaction expired")

    ctx.response.send_modal = failing_send_modal

    await invoke(cog, "feedback", fake_ctx)

    assert ctx.respond_calls[0]["args"] == ("Feedback failed.",)
    assert ctx.respond_calls[0]["ephemeral"] is True
