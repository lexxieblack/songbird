"""Auto-role assignment, rejoin restoration, and role cleanup."""

from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import discord
import pytest

from songbird.bot import SongbirdBot
from songbird.listeners import member_events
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


def _member(*, bot: bool = False, guild_roles: dict[int, Any] | None = None, roles: list[Any] | None = None) -> Any:
    return SimpleNamespace(
        id=7,
        name="bob",
        bot=bot,
        guild=_guild(guild_roles or {}),
        roles=roles or [],
        add_roles=AsyncMock(),
    )


def _settings(*role_ids: int, keep_roles: bool = False) -> ServerSettings:
    return ServerSettings(
        roles=RolesSettings(auto_role_ids=list(role_ids), keep_roles_enabled=keep_roles),
    )


def _install(
    bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
    *,
    settings: ServerSettings | None = None,
    stored_roles: list[int] | None = None,
) -> SimpleNamespace:
    server_settings = SimpleNamespace(
        get=AsyncMock(return_value=settings or ServerSettings()),
        clear_role=AsyncMock(),
    )
    member_roles = SimpleNamespace(
        record=AsyncMock(return_value=None),
        take=AsyncMock(return_value=stored_roles),
        purge_expired=AsyncMock(return_value=0),
    )
    monkeypatch.setattr(bot.services, "server_settings", server_settings)
    monkeypatch.setattr(bot.services, "member_roles", member_roles)
    monkeypatch.setattr(member_events, "BAN_WAIT_SECONDS", 0)
    load_roles_listener(bot)
    return SimpleNamespace(server_settings=server_settings, member_roles=member_roles)


def _listener(bot: SongbirdBot, name: str) -> Listener:
    return cast(Listener, next(listener for listener in vars(bot)["listeners"] if listener.__name__ == name))


async def test_bots_are_skipped_on_join(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _install(fake_bot, monkeypatch, settings=_settings(7))
    member = _member(bot=True, guild_roles={7: _role(7)})

    await _listener(fake_bot, "on_member_join")(member)

    service.server_settings.get.assert_not_awaited()
    member.add_roles.assert_not_awaited()


async def test_no_configured_roles_is_a_noop(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    _install(fake_bot, monkeypatch)
    member = _member(guild_roles={7: _role(7)})

    await _listener(fake_bot, "on_member_join")(member)

    member.add_roles.assert_not_awaited()


async def test_assignable_roles_are_added(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    _install(fake_bot, monkeypatch, settings=_settings(7, 8))
    member = _member(guild_roles={7: _role(7), 8: _role(8, position=5)})

    await _listener(fake_bot, "on_member_join")(member)

    assert [call.args[0].id for call in member.add_roles.await_args_list] == [7, 8]


async def test_unassignable_roles_are_skipped_but_the_rest_are_added(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(fake_bot, monkeypatch, settings=_settings(7, 8, 9))
    member = _member(
        guild_roles={
            7: _role(7),
            8: _role(8, position=20),
            9: _role(9, managed=True),
        }
    )

    await _listener(fake_bot, "on_member_join")(member)

    assert [call.args[0].id for call in member.add_roles.await_args_list] == [7]


@pytest.mark.parametrize(
    "error",
    [
        discord.Forbidden(cast(Any, SimpleNamespace(status=403, reason="Forbidden")), "Missing Access"),
        discord.NotFound(cast(Any, SimpleNamespace(status=404, reason="Not Found")), "Unknown Role"),
        discord.HTTPException(cast(Any, SimpleNamespace(status=500, reason="Server Error")), "boom"),
    ],
)
async def test_one_failed_role_does_not_block_the_rest(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
    error: discord.HTTPException,
) -> None:
    _install(fake_bot, monkeypatch, settings=_settings(7, 8))
    member = _member(guild_roles={7: _role(7), 8: _role(8)})
    member.add_roles.side_effect = [error, None]

    await _listener(fake_bot, "on_member_join")(member)

    assert member.add_roles.await_count == 2


async def test_stored_roles_are_restored_on_rejoin(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _install(
        fake_bot,
        monkeypatch,
        settings=_settings(keep_roles=True),
        stored_roles=[7, 8],
    )
    member = _member(guild_roles={7: _role(7), 8: _role(8, position=20)})

    await _listener(fake_bot, "on_member_join")(member)

    service.member_roles.take.assert_awaited_once_with(1, 7)
    assert [call.args[0].id for call in member.add_roles.await_args_list] == [7]


async def test_stored_roles_are_not_restored_when_disabled(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _install(fake_bot, monkeypatch, stored_roles=[7])
    member = _member(guild_roles={7: _role(7)})

    await _listener(fake_bot, "on_member_join")(member)

    service.member_roles.take.assert_not_awaited()
    member.add_roles.assert_not_awaited()


async def test_leaving_member_roles_are_stored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _install(fake_bot, monkeypatch, settings=_settings(keep_roles=True))
    member = _member(roles=[_role(1, default=True), _role(7), _role(8, managed=True), _role(9)])

    await _listener(fake_bot, "on_member_remove")(member)

    service.member_roles.record.assert_awaited_once_with(1, 7, (7, 9))


async def test_leaving_member_roles_are_not_stored_when_disabled(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _install(fake_bot, monkeypatch)
    member = _member(roles=[_role(7)])

    await _listener(fake_bot, "on_member_remove")(member)

    service.member_roles.record.assert_not_awaited()


async def test_banned_member_roles_are_not_stored(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _install(fake_bot, monkeypatch, settings=_settings(keep_roles=True))
    member = _member(roles=[_role(7)])
    member_events.mark_banned(1, 7)

    await _listener(fake_bot, "on_member_remove")(member)

    service.member_roles.record.assert_not_awaited()


async def test_on_ready_purges_expired_snapshots(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _install(fake_bot, monkeypatch)
    service.member_roles.purge_expired.return_value = 3

    await _listener(fake_bot, "on_ready")()
    # A reconnect fires on_ready again; the running loop must not be restarted.
    await _listener(fake_bot, "on_ready")()

    assert service.member_roles.purge_expired.await_count == 2


async def test_deleted_role_is_cleared_from_the_config(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _install(fake_bot, monkeypatch)
    role = SimpleNamespace(id=7, guild=SimpleNamespace(id=1))

    await _listener(fake_bot, "on_guild_role_delete")(role)

    service.server_settings.clear_role.assert_awaited_once_with(1, 7)


async def test_stored_role_lookup_failure_does_not_crash(
    fake_bot: SongbirdBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _install(fake_bot, monkeypatch, settings=_settings(keep_roles=True))
    service.member_roles.take.side_effect = RuntimeError("db down")
    member = _member(guild_roles={7: _role(7)})

    await _listener(fake_bot, "on_member_join")(member)

    member.add_roles.assert_not_awaited()


async def test_role_store_failure_is_swallowed(fake_bot: SongbirdBot, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _install(fake_bot, monkeypatch, settings=_settings(keep_roles=True))
    service.member_roles.record.side_effect = RuntimeError("db down")
    member = _member(roles=[_role(7)])

    await _listener(fake_bot, "on_member_remove")(member)

    service.member_roles.record.assert_awaited_once()
