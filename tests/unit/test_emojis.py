import importlib
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from songbird.utils import emojis


@pytest.fixture
def _restore_emojis() -> Iterator[None]:
    try:
        yield
    finally:
        os.environ["BOT__EMOJI_SET"] = "songbird"
        importlib.reload(emojis)


def test_defaults_to_songbird(monkeypatch: pytest.MonkeyPatch, _restore_emojis: Iterator[None]) -> None:
    monkeypatch.delenv("BOT__EMOJI_SET", raising=False)
    module = importlib.reload(emojis)
    assert module.ARROW_RIGHT.id == 1586871784915865801
    assert module.PORTAU_LOGO.id == 1586872712243060908


def test_env_var_selects_devbird(monkeypatch: pytest.MonkeyPatch, _restore_emojis: Iterator[None]) -> None:
    monkeypatch.setenv("BOT__EMOJI_SET", "devbird")
    module = importlib.reload(emojis)
    assert module.ARROW_RIGHT.id == 1506347098843648120
    assert module.CARD_JOKER.id == 1586872894481244171
    assert module.PORTAU_LOGO.id == 1586872896351899659


def test_dotenv_file_selects_devbird(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, _restore_emojis: Iterator[None]) -> None:
    monkeypatch.delenv("BOT__EMOJI_SET", raising=False)
    (tmp_path / ".env").write_text('BOT__EMOJI_SET="devbird"\n')
    module = importlib.reload(emojis)
    assert module.ARROW_RIGHT.id == 1506347098843648120
