"""Entry point wiring: main() maps failures to exit codes, async_main() runs the bot."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from songbird import __main__ as entrypoint
from songbird.config import Settings


def _install_runtime(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    container = object()
    bot = SimpleNamespace(
        load_cogs=MagicMock(),
        start=AsyncMock(),
        close=AsyncMock(),
        is_closed=MagicMock(return_value=False),
    )
    runtime = SimpleNamespace(
        container=container,
        bot=bot,
        create_container=AsyncMock(return_value=container),
        bot_cls=MagicMock(return_value=bot),
        load_listeners=MagicMock(),
    )
    monkeypatch.setattr("songbird.services.container.create_container", runtime.create_container)
    monkeypatch.setattr("songbird.bot.SongbirdBot", runtime.bot_cls)
    monkeypatch.setattr(entrypoint, "load_listeners", runtime.load_listeners)
    return runtime


def test_main_exits_1_on_config_error(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr("songbird.config.load_config", MagicMock(side_effect=ValueError("bad config")))

    with pytest.raises(SystemExit) as exc:
        entrypoint.main()

    assert exc.value.code == 1
    assert "Configuration error: bad config" in capsys.readouterr().err


def test_main_runs_async_main_with_loaded_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = SimpleNamespace(log_level="INFO")
    logger = MagicMock()
    async_main = MagicMock(return_value="coroutine")
    run = MagicMock()
    monkeypatch.setattr("songbird.config.load_config", MagicMock(return_value=settings))
    monkeypatch.setattr("songbird.utils.logging.setup_logging", MagicMock(return_value=logger))
    monkeypatch.setattr(entrypoint, "async_main", async_main)
    monkeypatch.setattr("asyncio.run", run)

    entrypoint.main()

    async_main.assert_called_once_with(settings, logger)
    run.assert_called_once_with("coroutine")


async def test_async_main_loads_cogs_and_listeners_before_start(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    runtime = _install_runtime(monkeypatch)

    await entrypoint.async_main(settings, MagicMock())

    runtime.create_container.assert_awaited_once_with(settings)
    runtime.bot_cls.assert_called_once_with(settings, runtime.container)
    runtime.bot.load_cogs.assert_called_once_with()
    runtime.load_listeners.assert_called_once_with(runtime.bot)
    runtime.bot.start.assert_awaited_once_with(settings.discord_token)


async def test_async_main_closes_bot_when_start_raises(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    runtime = _install_runtime(monkeypatch)
    runtime.bot.start.side_effect = RuntimeError("connection failed")
    runtime.bot.is_closed.return_value = False

    with pytest.raises(RuntimeError, match="connection failed"):
        await entrypoint.async_main(settings, MagicMock())

    runtime.bot.close.assert_awaited_once()


async def test_async_main_leaves_closed_bot_alone(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    runtime = _install_runtime(monkeypatch)
    runtime.bot.is_closed.return_value = True

    await entrypoint.async_main(settings, MagicMock())

    runtime.bot.close.assert_not_awaited()
