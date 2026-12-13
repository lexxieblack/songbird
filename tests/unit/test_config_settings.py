"""Settings defaults, validation and source precedence (toml > init > env)."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from songbird.config import Settings, load_config

BASE: dict[str, object] = {
    "DISCORD_TOKEN": "init-token",
    "bot": {},
    "blackwall": {},
    "db": {"url": "postgresql+psycopg://init"},
    "llm": {"api_key": "init-llm"},
    "search": {"api_key": "init-search"},
    "wolfram": {"api_key": "init-wolfram"},
    "translation": {"api_key": "init-translation"},
    "gif": {},
    "games": {},
    "links": {},
}


def _build(**overrides: object) -> Settings:
    values: dict[str, Any] = {"_env_file": None, **overrides}
    return Settings(**values)


def _settings(**overrides: object) -> Settings:
    return _build(**{**BASE, **overrides})


def test_defaults() -> None:
    settings = _settings()

    assert settings.log_level == "INFO"
    assert settings.bot.status == "online"
    assert settings.bot.activity == "Hello World"
    assert settings.bot.owner_id is None
    assert settings.bot.debug_guild_id is None
    assert settings.bot.help_banner_url is None
    assert settings.bot.support_banner_url is None
    assert settings.llm.model == "gemini-3.5-flash-lite"
    assert settings.llm.persona_prompt_path == "persona.md"
    assert settings.llm.message_count == 30
    assert settings.llm.retry.max_attempts == 5
    assert settings.llm.retry.initial_delay == 1.0
    assert settings.llm.retry.max_delay == 60.0
    assert settings.llm.export_cooldown_seconds == 7200
    assert settings.search.results_count == 5
    assert settings.search.cooldown_seconds == 10
    assert settings.search.country is None
    assert settings.db.retention_count == 200
    assert settings.db.pool_size == 5
    assert settings.db.max_overflow == 10
    assert settings.blackwall.image_url is None
    assert len(settings.links.root) == 0


def test_retention_count_must_be_even() -> None:
    with pytest.raises(ValidationError):
        _settings(db={"url": "postgresql+psycopg://init", "retention_count": 201})


def test_message_count_must_be_even() -> None:
    with pytest.raises(ValidationError):
        _settings(llm={"api_key": "init-llm", "message_count": 31})


def test_required_fields_are_enforced() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _build(bot={}, blackwall={}, db={"url": "x"}, llm={"api_key": "k"}, wolfram={"api_key": "w"}, links={})

    missing = {error["loc"] for error in excinfo.value.errors()}
    assert ("DISCORD_TOKEN",) in missing


def test_nested_env_vars_use_double_underscore(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISCORD_TOKEN", "env-token")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("BOT__OWNER_ID", "42")
    monkeypatch.setenv("BOT__ACTIVITY", "env-activity")
    monkeypatch.setenv("DB__URL", "postgresql+psycopg://env")
    monkeypatch.setenv("LLM__API_KEY", "env-llm")
    monkeypatch.setenv("LLM__RETRY__MAX_ATTEMPTS", "9")
    monkeypatch.setenv("WOLFRAM__API_KEY", "env-wolfram")
    monkeypatch.setenv("SEARCH__API_KEY", "env-search")
    monkeypatch.setenv("SEARCH__COUNTRY", "gb")
    monkeypatch.setenv("TRANSLATION__API_KEY", "env-translation")

    settings = _build(blackwall={}, gif={}, games={}, links={})

    assert settings.discord_token == "env-token"
    assert settings.log_level == "DEBUG"
    assert settings.bot.owner_id == 42
    assert settings.bot.activity == "env-activity"
    assert settings.db.url == "postgresql+psycopg://env"
    assert settings.llm.api_key == "env-llm"
    assert settings.llm.retry.max_attempts == 9
    assert settings.wolfram.api_key == "env-wolfram"
    assert settings.search.api_key == "env-search"
    assert settings.search.country == "GB"
    assert settings.translation.api_key == "env-translation"


def test_nested_debug_guild_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT__DEBUG_GUILD_ID", "123")

    assert _build(**BASE).bot.debug_guild_id == 123


def test_nested_debug_guild_dotenv(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("BOT__DEBUG_GUILD_ID=123\n")

    values: dict[str, Any] = {"_env_file": env_file, **{key: value for key, value in BASE.items() if key != "bot"}}
    settings = Settings(**values)

    assert settings.bot.debug_guild_id == 123


def test_init_kwargs_beat_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM__API_KEY", "env-llm")
    monkeypatch.setenv("BOT__OWNER_ID", "1")

    settings = _settings(llm={"api_key": "init-wins"}, bot={"owner_id": 2})

    assert settings.llm.api_key == "init-wins"
    assert settings.bot.owner_id == 2


def test_invalid_env_value_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT__OWNER_ID", "not-a-number")

    with pytest.raises(ValidationError):
        _build(**BASE)


def test_toml_beats_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        "\n".join(
            [
                'DISCORD_TOKEN = "toml-token"',
                'log_level = "WARNING"',
                "[bot]",
                "owner_id = 7",
                "debug_guild_id = 11",
                "[blackwall]",
                "[db]",
                'url = "postgresql+psycopg://toml"',
                "[llm]",
                'api_key = "toml-llm"',
                "[search]",
                'api_key = "toml-search"',
                "[wolfram]",
                'api_key = "toml-wolfram"',
                "[translation]",
                'api_key = "toml-translation"',
                "[gif]",
                "[games]",
                "[links]",
            ]
        )
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BOT__OWNER_ID", "99")
    monkeypatch.setenv("LLM__API_KEY", "env-llm")
    monkeypatch.setenv("TRANSLATION__API_KEY", "env-translation")

    settings = _build()

    assert settings.discord_token == "toml-token"
    assert settings.log_level == "WARNING"
    assert settings.bot.owner_id == 7
    assert settings.bot.debug_guild_id == 11
    assert settings.llm.api_key == "toml-llm"
    assert settings.search.api_key == "toml-search"
    assert settings.translation.api_key == "toml-translation"


def test_load_config_reads_config_toml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "config.toml").write_text(
        "\n".join(
            [
                'DISCORD_TOKEN = "toml-token"',
                "[bot]",
                "owner_id = 8",
                "[blackwall]",
                "[db]",
                'url = "postgresql+psycopg://toml"',
                "[llm]",
                'api_key = "toml-llm"',
                "[search]",
                'api_key = "toml-search"',
                "[wolfram]",
                'api_key = "toml-wolfram"',
                "[translation]",
                'api_key = "toml-translation"',
                "[gif]",
                "[games]",
                "[links]",
            ]
        )
    )
    monkeypatch.chdir(tmp_path)

    settings = load_config()

    assert settings.bot.owner_id == 8
    assert settings.llm.api_key == "toml-llm"
    assert settings.search.api_key == "toml-search"
    assert settings.translation.api_key == "toml-translation"


def test_links_root_model_parses_domain_overrides() -> None:
    settings = _settings(
        links={
            "example.com": {
                "swap": "fxtwitter.com",
                "follow": True,
                "clean": False,
                "clean_exceptions": ["id"],
                "chat": True,
                "pagination": {"format": "{url}/page/{page}", "per_page": 5, "api": "https://api.example"},
            }
        }
    )

    mapping = settings.links.root["example.com"]
    assert mapping.swap == "fxtwitter.com"
    assert mapping.follow is True
    assert mapping.clean is False
    assert mapping.clean_exceptions == ["id"]
    assert mapping.chat is True
    assert mapping.pagination is not None
    assert mapping.pagination.per_page == 5
    assert mapping.pagination.api == "https://api.example"


def test_links_pagination_rejects_per_page_below_one() -> None:
    # Regression: per_page = 0 reached `-(-count // per_page)` and raised ZeroDivisionError.
    with pytest.raises(ValidationError):
        _settings(links={"example.com": {"pagination": {"per_page": 0}}})


def test_links_pagination_defaults() -> None:
    settings = _settings(links={"*": {}})

    mapping = settings.links.root["*"]
    assert mapping.pagination is None
    assert mapping.swap is None


def test_support_links_parse() -> None:
    settings = _settings(bot={"support_links": [{"label": "Ko-fi", "url": "https://ko-fi.com/example"}]})

    assert settings.bot.support_links[0].label == "Ko-fi"
    assert settings.bot.support_links[0].url == "https://ko-fi.com/example"


def test_support_links_default_empty() -> None:
    assert _settings().bot.support_links == []


def test_presence_status_is_normalised_and_validated() -> None:
    assert _settings(bot={"status": " DND "}).bot.status == "dnd"

    with pytest.raises(ValidationError):
        _settings(bot={"status": "away"})
    with pytest.raises(ValidationError):
        _settings(bot={"status": "streaming"})


def test_activity_is_trimmed_and_bounded() -> None:
    assert _settings(bot={"activity": "  hello  "}).bot.activity == "hello"
    assert _settings(bot={"activity": "   "}).bot.activity is None

    with pytest.raises(ValidationError):
        _settings(bot={"activity": "x" * 129})


def test_privacy_and_terms_urls() -> None:
    settings = _settings(bot={"source_code_url": "https://github.com/example/songbird"})

    assert settings.bot.privacy_policy_url == "https://github.com/example/songbird/blob/main/PRIVACY.md"
    assert settings.bot.terms_of_service_url == "https://github.com/example/songbird/blob/main/TERMS.md"
    assert settings.bot.issues_url == "https://github.com/example/songbird/issues"


def test_privacy_and_terms_urls_absent_without_source() -> None:
    settings = _settings()

    assert settings.bot.privacy_policy_url is None
    assert settings.bot.terms_of_service_url is None
    assert settings.bot.issues_url is None


def test_unknown_nested_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _settings(bot={"fallback_modle": "typo"})


def test_unknown_link_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _settings(links={"example.com": {"swapp": "fxtwitter.com"}})


def test_unknown_top_level_key_is_still_ignored() -> None:
    assert _settings(unknown_key="ignored").log_level == "INFO"


def test_urls_must_be_absolute_http() -> None:
    with pytest.raises(ValidationError):
        _settings(bot={"source_code_url": "github.com/example/songbird"})
    with pytest.raises(ValidationError):
        _settings(blackwall={"image_url": "ftp://example.com/banner.png"})
    with pytest.raises(ValidationError):
        _settings(bot={"support_links": [{"label": "Ko-fi", "url": "ko-fi.com/example"}]})
    with pytest.raises(ValidationError):
        _settings(links={"example.com": {"pagination": {"api": "api.example.com"}}})


def test_blank_optional_urls_become_none() -> None:
    settings = _settings(
        bot={"source_code_url": "  ", "help_banner_url": "", "support_banner_url": "   "},
        blackwall={"image_url": "", "warning_url": " "},
        links={"example.com": {"pagination": {"api": ""}}},
    )

    assert settings.bot.source_code_url is None
    assert settings.bot.help_banner_url is None
    assert settings.bot.support_banner_url is None
    assert settings.blackwall.image_url is None
    assert settings.blackwall.warning_url is None
    pagination = settings.links.root["example.com"].pagination
    assert pagination is not None
    assert pagination.api is None


def test_source_url_strips_trailing_slash() -> None:
    settings = _settings(bot={"source_code_url": "https://github.com/example/songbird/"})

    assert settings.bot.source_code_url == "https://github.com/example/songbird"
    assert settings.bot.privacy_policy_url == "https://github.com/example/songbird/blob/main/PRIVACY.md"


def test_required_support_link_url_rejects_blank() -> None:
    with pytest.raises(ValidationError):
        _settings(bot={"support_links": [{"label": "Ko-fi", "url": "   "}]})


@pytest.mark.parametrize("fmt", ["{url}", "{url}/{section}", "{}", "{url}{page}{url}"])
def test_pagination_format_requires_url_and_page(fmt: str) -> None:
    with pytest.raises(ValidationError):
        _settings(links={"example.com": {"pagination": {"format": fmt}}})


def test_pagination_format_accepts_format_specs() -> None:
    settings = _settings(links={"example.com": {"pagination": {"format": "{url}/p{page:02d}"}}})

    mapping = settings.links.root["example.com"]
    assert mapping.pagination is not None
    assert mapping.pagination.format == "{url}/p{page:02d}"


@pytest.mark.parametrize("value", ["eng,deu", "en", "eng++deu", "ENG+deu"])
def test_ocr_languages_must_be_plus_joined_codes(value: str) -> None:
    with pytest.raises(ValidationError):
        _settings(translation={"api_key": "init-translation", "ocr_languages": value})


def test_ocr_languages_accepts_underscore_variants() -> None:
    settings = _settings(translation={"api_key": "init-translation", "ocr_languages": "eng+chi_sim+chi_tra"})

    assert settings.translation.ocr_languages == "eng+chi_sim+chi_tra"


def test_log_level_is_normalised_and_validated() -> None:
    assert _settings(log_level=" debug ").log_level == "DEBUG"

    with pytest.raises(ValidationError):
        _settings(log_level="verbose")


def test_retry_bounds_and_ordering() -> None:
    with pytest.raises(ValidationError):
        _settings(llm={"api_key": "init-llm", "retry": {"max_attempts": 0}})
    with pytest.raises(ValidationError):
        _settings(llm={"api_key": "init-llm", "retry": {"initial_delay": 10, "max_delay": 5}})

    settings = _settings(llm={"api_key": "init-llm", "retry": {"initial_delay": 2, "max_delay": 2}})
    assert settings.llm.retry.initial_delay == 2


def test_numeric_bounds_are_enforced() -> None:
    with pytest.raises(ValidationError):
        _settings(llm={"api_key": "init-llm", "export_cooldown_seconds": -1})
    with pytest.raises(ValidationError):
        _settings(translation={"api_key": "init-translation", "max_image_bytes": 0})
    with pytest.raises(ValidationError):
        _settings(gif={"cooldown_seconds": -1})
    with pytest.raises(ValidationError):
        _settings(gif={"max_side": 15})
    with pytest.raises(ValidationError):
        _settings(gif={"fps": 61})


def test_gif_default_duration_cannot_exceed_max() -> None:
    with pytest.raises(ValidationError):
        _settings(gif={"default_duration_seconds": 31, "max_duration_seconds": 30})


def test_gif_upper_bounds_are_accepted() -> None:
    settings = _settings(gif={"max_side": 16, "fps": 60})

    assert settings.gif.max_side == 16
    assert settings.gif.fps == 60


def test_support_link_label_is_trimmed_and_bounded() -> None:
    settings = _settings(bot={"support_links": [{"label": "  Ko-fi  ", "url": "https://ko-fi.com/example"}]})
    assert settings.bot.support_links[0].label == "Ko-fi"

    with pytest.raises(ValidationError):
        _settings(bot={"support_links": [{"label": "   ", "url": "https://ko-fi.com/example"}]})
    with pytest.raises(ValidationError):
        _settings(bot={"support_links": [{"label": "x" * 81, "url": "https://ko-fi.com/example"}]})


def test_support_links_are_capped_at_five() -> None:
    links = [{"label": f"Link {index}", "url": "https://example.com"} for index in range(6)]

    with pytest.raises(ValidationError):
        _settings(bot={"support_links": links})


def test_games_defaults_match_the_plan() -> None:
    games = _settings().games

    assert games.enabled is True
    assert games.starting_balance == 500
    assert games.claim_amount == 100
    assert games.streak_bonus == 25
    assert games.streak_bonus_cap == 250
    assert games.wager_cap_percent == 100
    assert games.game_ttl_hours == 24
    assert games.idle_claim_minutes == 10
    assert games.lobby_ttl_minutes == 30
    assert games.match_retention_days == 90
    assert games.daily_max_guesses == 6
    assert games.answer_list == "answers.txt"
    assert games.allowed_list == "allowed.txt"


def test_games_reject_impossible_bounds() -> None:
    with pytest.raises(ValidationError):
        _settings(games={"wager_cap_percent": 0})
    with pytest.raises(ValidationError):
        _settings(games={"starting_balance": -1})
    with pytest.raises(ValidationError):
        _settings(games={"lobby_ttl_minutes": 0})


def test_disabled_games_are_trimmed_and_deduplicated() -> None:
    settings = _settings(games={"disabled_games": [" dummy ", "", "dummy", "other"]})

    assert settings.games.disabled_games == ["dummy", "other"]
