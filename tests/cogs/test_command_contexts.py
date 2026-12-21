"""Every command's install and interaction policy is explicit and testable."""

import importlib
from typing import Any, cast

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.cogs import EXTENSIONS

pytestmark = pytest.mark.discord

_ALL_CONTEXTS = {
    discord.InteractionContextType.guild,
    discord.InteractionContextType.bot_dm,
    discord.InteractionContextType.private_channel,
}
_ALL_INSTALLS = {
    discord.IntegrationType.guild_install,
    discord.IntegrationType.user_install,
}

_BOTH = (_ALL_CONTEXTS, _ALL_INSTALLS)
_SERVER = ({discord.InteractionContextType.guild}, {discord.IntegrationType.guild_install})
_PERSONAL = (_ALL_CONTEXTS, {discord.IntegrationType.user_install})

EXPECTED = {
    "translate": _BOTH,
    "Translate": _BOTH,
    "file": _BOTH,
    "wolfram": _BOTH,
    "search": _BOTH,
    "convert": _BOTH,
    "fix": _BOTH,
    "gif": _BOTH,
    "ping": _BOTH,
    "summary": _BOTH,
    "quickchat": _BOTH,
    "chat": _BOTH,
    "help": _BOTH,
    "changelog": _BOTH,
    "about": _BOTH,
    "support": _BOTH,
    "feedback": _BOTH,
    "user-settings": _PERSONAL,
    "server-settings": _SERVER,
    "blackwall": _SERVER,
    "games": _BOTH,
    "transmission": _BOTH,
}

# Owner commands deliberately inherit the bot defaults and never appear in /help.
OWNER = {
    "ban-user",
    "unban-user",
    "list-user-bans",
    "ban-guild",
    "unban-guild",
    "list-guild-bans",
    "bot-settings",
}


def _commands(bot: SongbirdBot) -> dict[str, Any]:
    for extension in EXTENSIONS:
        importlib.import_module(extension).setup(bot)

    commands: dict[str, Any] = {}
    for cog in cast(list[Any], cast(Any, bot).cogs):
        for command in cog.get_commands():
            commands[command.name] = command
    return commands


def test_every_public_command_declares_its_policy(fake_bot: SongbirdBot) -> None:
    commands = _commands(fake_bot)

    assert set(commands) == set(EXPECTED) | OWNER
    for name, (contexts, integrations) in EXPECTED.items():
        command = commands[name]
        assert command.contexts == contexts, name
        assert command.integration_types == integrations, name

    for name in OWNER:
        command = commands[name]
        assert command.contexts is None, name
        assert command.integration_types is None, name
