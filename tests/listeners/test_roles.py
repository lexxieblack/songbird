"""Auto-role assignment on join and role cleanup."""

from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.listeners.roles import load_roles_listener
from songbird.models.server_settings import RolesSettings, ServerSettings

pytestmark = pytest.mark.discord

Listener = Callable[..., Awaitable[None]]


def _role(role_id: int, *, position: int = 1, managed: bool = False, default: bool = False) -> Any:
    return SimpleNamespace(
        id=role_id,
        position=position,
        managed=managed,
        is_default=lambda: default,
    )


def _me(top_position: int = 10) -> Any:
    return SimpleNamespace(top_role=SimpleNamespace(position=top_position))


def _guild(roles: dict[int, Any], *, me: Any = None) -> Any:
    return SimpleNamespace(id=1, me=me or _me(), get_role=lambda role_id: roles.get(role_id))


def _member(*, bot: bool = False, roles: dict[int, Any] | None = None) -> Any:
    return SimpleNamespace(
        id=7,
        name="bob",
        bot=bot,
        guild=_guild(roles or {}),
        add_roles=AsyncMock(),
    )


def _settings(*role_ids: int) -> ServerSettings:
    return ServerSettings(roles=RolesSettings(auto_role_ids=list(role_ids)))


def _install(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
    *,
    settings: ServerSettings | None = None,
) -> SimpleNamespace:
    service = SimpleNamespace(
        get=AsyncMock(return_value=settings or ServerSettings()),
        clear_role=AsyncMock(),
    )
    monkeypatch.setattr(bot.services, "server_settings", service)
    load_roles_listener(bot)
    return service


def _listener(bot: SongbirdBot, name: str) -> Listener:
    return cast(Listener, next(listener for listener in vars(bot)["listeners"] if listener.__name__ == name))


async def test_bots_are_skipped(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _install(fake_bot, monkeypatch, settings=_settings(7))
    member = _member(bot=True, roles={7: _role(7)})

    await _listener(fake_bot, "on_member_join")(member)

    service.get.assert_not_awaited()
    member.add_roles.assert_not_awaited()


async def test_no_configured_roles_is_a_noop(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    _install(fake_bot, monkeypatch)
    member = _member(roles={7: _role(7)})

    await _listener(fake_bot, "on_member_join")(member)

    member.add_roles.assert_not_awaited()


async def test_assignable_roles_are_added(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    _install(fake_bot, monkeypatch, settings=_settings(7, 8))
    member = _member(roles={7: _role(7), 8: _role(8, position=5)})

    await _listener(fake_bot, "on_member_join")(member)

    assert [call.args[0].id for call in member.add_roles.await_args_list] == [7, 8]


async def test_unassignable_roles_are_skipped_but_the_rest_are_added(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(fake_bot, monkeypatch, settings=_settings(7, 8, 9))
    member = _member(
        roles={
            7: _role(7),
            8: _role(8, position=20),
            9: _role(9, managed=True),
        }
    )

    await _listener(fake_bot, "on_member_join")(member)

    assert [call.args[0].id for call in member.add_roles.await_args_list] == [7]


async def test_one_failed_role_does_not_block_the_rest(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(fake_bot, monkeypatch, settings=_settings(7, 8))
    member = _member(roles={7: _role(7), 8: _role(8)})
    member.add_roles.side_effect = [
        discord.Forbidden(cast(Any, SimpleNamespace(status=403, reason="Forbidden")), "Missing Access"),
        None,
    ]

    await _listener(fake_bot, "on_member_join")(member)

    assert member.add_roles.await_count == 2


async def test_deleted_role_is_cleared_from_the_config(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _install(fake_bot, monkeypatch)
    role = SimpleNamespace(id=7, guild=SimpleNamespace(id=1))

    await _listener(fake_bot, "on_guild_role_delete")(role)

    service.clear_role.assert_awaited_once_with(1, 7)
