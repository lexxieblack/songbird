import logging
import re
from string import Formatter
from typing import Annotated, Self
from urllib.parse import urlparse

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    RootModel,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict, TomlConfigSettingsSource

_HTTP_SCHEMES = {"http", "https"}
_OCR_LANGUAGES = re.compile(r"^[a-z]{3}(?:_[a-z]{3})?(?:\+[a-z]{3}(?:_[a-z]{3})?)*$")


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        return value.strip() or None
    return value


def _require_http_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in _HTTP_SCHEMES or not parsed.netloc:
        raise ValueError("must be an absolute http(s) URL")
    return value


def _optional_http_url(value: str | None) -> str | None:
    return None if value is None else _require_http_url(value)


def _optional_source_url(value: str | None) -> str | None:
    return None if value is None else _require_http_url(value.rstrip("/"))


HttpUrlStr = Annotated[str, AfterValidator(_require_http_url)]
OptionalHttpUrlStr = Annotated[str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional_http_url)]
SourceCodeUrl = Annotated[str | None, BeforeValidator(_blank_to_none), AfterValidator(_optional_source_url)]


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PaginationSettings(_ConfigModel):
    format: str = "{url}/{page}"
    per_page: int = Field(default=10, ge=1)
    api: OptionalHttpUrlStr = None

    @field_validator("format")
    @classmethod
    def _require_url_and_page(cls, value: str) -> str:
        fields = [name for _, name, _, _ in Formatter().parse(value) if name is not None]
        if len(fields) != 2 or set(fields) != {"url", "page"}:
            raise ValueError("format must contain exactly {url} and {page}")
        return value


class _DomainMapping(_ConfigModel):
    swap: str | None = None
    follow: bool | None = None
    clean: bool | None = None
    clean_exceptions: list[str] | None = None
    chat: bool | None = None
    pagination: PaginationSettings | None = None


class SupportLink(_ConfigModel):
    label: str = Field(min_length=1, max_length=80)
    url: HttpUrlStr

    @field_validator("label", mode="before")
    @classmethod
    def _strip_label(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


_PRESENCE_STATUSES = {"online", "idle", "dnd", "invisible"}


class BotSettings(_ConfigModel):
    status: str = "online"
    activity: str | None = Field(default="Hello World", min_length=1, max_length=128)
    short_description: str = "Song So Mi, netrunner, ex-FIA — now taking calls wherever you are. She'll talk, translate, run the numbers, and scrub the trackers off your links. Ask her anything; she's heard worse."
    owner_id: int | None = None
    feedback_channel_id: int | None = None
    source_code_url: SourceCodeUrl = None
    help_banner_url: OptionalHttpUrlStr = None
    support_banner_url: OptionalHttpUrlStr = None
    support_links: list[SupportLink] = Field(default_factory=list, max_length=5)
    debug_guild_id: int | None = None
    management_guild_id: int | None = None

    @field_validator("status", mode="before")
    @classmethod
    def _normalise_status(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        normalised = value.strip().lower()
        if normalised not in _PRESENCE_STATUSES:
            raise ValueError(f"status must be one of {', '.join(sorted(_PRESENCE_STATUSES))}")
        return normalised

    @field_validator("activity", mode="before")
    @classmethod
    def _strip_activity(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return value.strip() or None

    @property
    def privacy_policy_url(self) -> str | None:
        if self.source_code_url:
            return f"{self.source_code_url}/blob/main/PRIVACY.md"
        return None

    @property
    def terms_of_service_url(self) -> str | None:
        if self.source_code_url:
            return f"{self.source_code_url}/blob/main/TERMS.md"
        return None

    @property
    def issues_url(self) -> str | None:
        if self.source_code_url:
            return f"{self.source_code_url}/issues"
        return None


class BlackwallSettings(_ConfigModel):
    image_url: OptionalHttpUrlStr = None
    warning_url: OptionalHttpUrlStr = None


class DatabaseSettings(_ConfigModel):
    url: str
    pool_size: int = Field(default=5, ge=1)
    max_overflow: int = Field(default=10, ge=0)
    pool_timeout: int = Field(default=30, ge=1)
    pool_recycle: int = Field(default=1800, ge=0)
    echo: bool = False
    retention_count: int = Field(default=200, ge=2)

    @field_validator("retention_count")
    @classmethod
    def _retention_must_be_even(cls, value: int) -> int:
        if value % 2:
            raise ValueError("retention_count must be even so a user/model pair is not split")
        return value


class LLMRetrySettings(_ConfigModel):
    max_attempts: int = Field(default=5, ge=1)
    initial_delay: float = Field(default=1.0, ge=0)
    max_delay: float = Field(default=60.0, ge=0)

    @model_validator(mode="after")
    def _delays_in_order(self) -> Self:
        if self.initial_delay > self.max_delay:
            raise ValueError("initial_delay must not exceed max_delay")
        return self


class LLMSettings(_ConfigModel):
    model: str = "gemini-3.5-flash-lite"
    fallback_model: str = "gemma-4-31b-it"
    message_count: int = Field(default=30, ge=2)
    files_enabled: bool = True
    files_max_per_turn: int = Field(default=3, ge=1, le=10)
    files_max_chars: int = Field(default=60_000, ge=1)
    files_context_chars: int = Field(default=8_000, ge=0)
    attachments_enabled: bool = True
    attachments_max_per_turn: int = Field(default=4, ge=1, le=10)
    attachments_max_text_chars: int = Field(default=30_000, ge=1)
    attachments_max_text_total_chars: int = Field(default=60_000, ge=1)
    attachments_max_image_bytes: int = Field(default=8_000_000, ge=1)
    attachments_max_image_side: int = Field(default=2048, ge=64)
    attachments_max_total_bytes: int = Field(default=16_000_000, ge=1)
    persona_prompt_path: str = "persona.md"
    summary_prompt_path: str = "summary.md"
    quickchat_prompt_path: str = "quickchat.md"
    reload_prompts: bool = False
    api_key: str
    retry: LLMRetrySettings = LLMRetrySettings()
    export_cooldown_seconds: int = Field(default=7200, ge=0)

    @field_validator("message_count")
    @classmethod
    def _even_message_count(cls, value: int) -> int:
        # Gemini needs alternating roles; an even window always starts on a user turn.
        if value % 2:
            raise ValueError("message_count must be even so the history starts on a user turn")
        return value


class WolframSettings(_ConfigModel):
    api_key: str


class SearchSettings(_ConfigModel):
    api_key: str
    results_count: int = Field(default=5, ge=1, le=10)
    cooldown_seconds: int = Field(default=10, ge=0)
    timeout_seconds: int = Field(default=5, ge=1)
    country: str | None = None

    @field_validator("country")
    @classmethod
    def _normalise_country(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = value.strip().upper()
        if len(code) != 2 or not code.isalpha():
            raise ValueError("country must be a two-letter code")
        return code


class TranslationSettings(_ConfigModel):
    api_key: str
    image_cooldown_seconds: int = Field(default=30, ge=0)
    max_image_bytes: int = Field(default=8 * 1024 * 1024, ge=1)
    max_image_side: int = Field(default=2000, ge=1)
    ocr_languages: str = "eng+swe+deu+fra+spa+por+ita+nld+pol+rus+jpn+chi_sim+chi_tra+kor"
    tesseract_binary: str = "tesseract"

    @field_validator("ocr_languages")
    @classmethod
    def _validate_ocr_languages(cls, value: str) -> str:
        if not _OCR_LANGUAGES.fullmatch(value):
            raise ValueError("ocr_languages must be three-letter codes joined by +")
        return value


class GifSettings(_ConfigModel):
    sources: list[str] = [
        "twitter.com",
        "x.com",
        "bsky.app",
        "tiktok.com",
        "instagram.com",
        "youtube.com",
        "youtu.be",
        "reddit.com",
        "discordapp.com",
        "discordapp.net",
    ]
    max_source_bytes: int = Field(default=100 * 1024 * 1024, ge=1)
    max_output_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    max_duration_seconds: int = Field(default=30, ge=1)
    default_duration_seconds: int = Field(default=15, ge=1)
    max_side: int = Field(default=480, ge=16)
    fps: int = Field(default=15, ge=1, le=60)
    cooldown_seconds: int = Field(default=30, ge=0)
    ffmpeg_timeout_seconds: int = Field(default=120, ge=1)
    cookies_file: str | None = None

    @model_validator(mode="after")
    def _default_duration_fits(self) -> Self:
        if self.default_duration_seconds > self.max_duration_seconds:
            raise ValueError("default_duration_seconds must not exceed max_duration_seconds")
        return self


class GamesSettings(_ConfigModel):
    enabled: bool = True
    starting_balance: int = Field(default=500, ge=0)
    claim_amount: int = Field(default=100, ge=0)
    streak_bonus: int = Field(default=25, ge=0)
    streak_bonus_cap: int = Field(default=250, ge=0)
    wager_cap_percent: int = Field(default=100, ge=1, le=100)
    game_ttl_hours: int = Field(default=24, ge=1)
    idle_claim_minutes: int = Field(default=10, ge=1)
    lobby_ttl_minutes: int = Field(default=30, ge=1)
    match_retention_days: int = Field(default=90, ge=1)
    daily_max_guesses: int = Field(default=6, ge=1)
    answer_list: str = "answers.txt"
    allowed_list: str = "allowed.txt"
    hangman_list: str = "hangman.txt"
    disabled_games: list[str] = Field(default_factory=list)

    @field_validator("disabled_games")
    @classmethod
    def _normalise_disabled_games(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(name.strip() for name in value if name.strip()))


class LinksSettings(RootModel[dict[str, _DomainMapping]]):
    pass


class WebSettings(_ConfigModel):
    enabled: bool = False
    base_url: HttpUrlStr = "http://127.0.0.1:8000"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    oauth_client_id: str = ""
    oauth_client_secret: str = ""
    secret_key: str = ""
    debug: bool = False
    allowed_hosts: list[str] = Field(default_factory=list)


class Settings(BaseSettings):
    """Main application settings."""

    discord_token: str = Field(validation_alias="DISCORD_TOKEN")
    log_level: str = "INFO"

    bot: BotSettings
    blackwall: BlackwallSettings
    db: DatabaseSettings
    llm: LLMSettings
    search: SearchSettings
    wolfram: WolframSettings
    translation: TranslationSettings
    gif: GifSettings
    games: GamesSettings
    links: LinksSettings
    web: WebSettings = WebSettings()

    model_config = SettingsConfigDict(
        extra="ignore",
        toml_file="config.toml",
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalise_log_level(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        level = value.strip().upper()
        if level not in logging.getLevelNamesMapping():
            raise ValueError(f"log_level must be one of {', '.join(sorted(logging.getLevelNamesMapping()))}")
        return level

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            TomlConfigSettingsSource(settings_cls),
            init_settings,
            env_settings,
            dotenv_settings,
            file_secret_settings,
        )


def load_config() -> Settings:
    return Settings()  # type: ignore[call-arg]
