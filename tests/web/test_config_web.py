from typing import Any

import pytest

from songbird.config import Settings

BASE: dict[str, Any] = {
    "DISCORD_TOKEN": "token",
    "bot": {},
    "blackwall": {},
    "db": {"url": "postgresql+psycopg://x"},
    "llm": {"api_key": "k"},
    "search": {"api_key": "s"},
    "wolfram": {"api_key": "w"},
    "translation": {"api_key": "t"},
    "gif": {},
    "games": {},
    "links": {},
}


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"_env_file": None, **BASE, **overrides}
    return Settings(**values)


def test_web_defaults_are_disabled() -> None:
    web = _settings().web

    assert web.enabled is False
    assert web.base_url == "http://127.0.0.1:8000"
    assert web.host == "127.0.0.1"
    assert web.port == 8000
    assert web.debug is False
    assert web.allowed_hosts == []
    assert web.oauth_client_id == ""
    assert web.secret_key == ""


def test_web_env_secrets_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB__SECRET_KEY", "secret")
    monkeypatch.setenv("WEB__OAUTH_CLIENT_ID", "client")
    monkeypatch.setenv("WEB__OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("WEB__ALLOWED_HOSTS", '["dashboard.example.com"]')

    web = _settings().web

    assert web.secret_key == "secret"
    assert web.oauth_client_id == "client"
    assert web.oauth_client_secret == "client-secret"
    assert web.allowed_hosts == ["dashboard.example.com"]


def test_web_base_url_and_port_are_validated() -> None:
    with pytest.raises(ValueError):
        _settings(web={"base_url": "dashboard.example.com"})
    with pytest.raises(ValueError):
        _settings(web={"port": 70000})
    with pytest.raises(ValueError):
        _settings(web={"typo": True})
