from pydantic import BaseModel, Field, RootModel, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict, TomlConfigSettingsSource


class PaginationSettings(BaseModel):
    format: str = "{url}/{page}"
    per_page: int = Field(default=10, ge=1)
    api: str | None = None


class _DomainMapping(BaseModel):
    swap: str | None = None
    follow: bool | None = None
    clean: bool | None = None
    clean_exceptions: list[str] | None = None
    chat: bool | None = None
    pagination: PaginationSettings | None = None


class SupportLink(BaseModel):
    label: str
    url: str


_PRESENCE_STATUSES = {"online", "idle", "dnd", "invisible"}


class BotSettings(BaseModel):
    command_prefix: str = "/"
    status: str = "online"
    activity: str | None = Field(default="Hello World", min_length=1, max_length=128)
    short_description: str = "Song So Mi, netrunner, ex-FIA — now taking calls wherever you are. She'll talk, translate, run the numbers, and scrub the trackers off your links. Ask her anything; she's heard worse."
    owner_id: int | None = None
    feedback_channel_id: int | None = None
    source_code_url: str | None = None
    help_banner_url: str | None = None
    support_banner_url: str | None = None
    support_links: list[SupportLink] = []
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


class BlackwallSettings(BaseModel):
    image_url: str | None = None
    warning_url: str | None = None


class DatabaseSettings(BaseModel):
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


class LLMRetrySettings(BaseModel):
    max_attempts: int = 5
    initial_delay: float = 1.0
    max_delay: float = 60.0


class LLMSettings(BaseModel):
    model: str = "gemini-3.5-flash-lite"
    fallback_model: str = "gemma-4-31b-it"
    message_count: int = 30
    system_prompt_path: str = "prompts/default.xml"
    summary_system_prompt: str = "Briefly summarize the given text concisely, capturing the main points and key details. Do not add any personal opinions or additional information. Keep the summary clear and to the point."
    quickchat_system_prompt: str = "Your purpose is to provide precise and factual answers using your advanced data analysis capabilities. For this interaction, you have access to Google Search and URL lookups. Provide concise, direct answers. When providing measurements, use metric units (e.g. kg, meter, celsius, etc.). Keep the answer concise and to the point, under 2000 characters. Be brief."
    api_key: str
    retry: LLMRetrySettings = LLMRetrySettings()
    export_cooldown_seconds: int = 7200


class WolframSettings(BaseModel):
    api_key: str


class TranslationSettings(BaseModel):
    api_key: str
    image_cooldown_seconds: int = 30
    max_image_bytes: int = 8 * 1024 * 1024
    max_image_side: int = 2000
    ocr_languages: str = "eng+swe+deu+fra+spa+por+ita+nld+pol+rus+jpn+chi_sim+chi_tra+kor"
    tesseract_binary: str = "tesseract"


class GifSettings(BaseModel):
    sources: list[str] = [
        "twitter.com",
        "x.com",
        "bsky.app",
        "tiktok.com",
        "instagram.com",
        "youtube.com",
        "youtu.be",
        "reddit.com",
    ]
    max_source_bytes: int = 100 * 1024 * 1024
    max_output_bytes: int = 10 * 1024 * 1024
    max_duration_seconds: int = 30
    default_duration_seconds: int = 15
    max_side: int = 480
    fps: int = 15
    cooldown_seconds: int = 30
    ffmpeg_timeout_seconds: int = 120
    cookies_file: str | None = None


class LinksSettings(RootModel[dict[str, _DomainMapping]]):
    pass


class Settings(BaseSettings):
    """Main application settings."""

    discord_token: str = Field(validation_alias="DISCORD_TOKEN")
    log_level: str = "INFO"

    bot: BotSettings
    blackwall: BlackwallSettings
    db: DatabaseSettings
    llm: LLMSettings
    wolfram: WolframSettings
    translation: TranslationSettings
    gif: GifSettings
    links: LinksSettings

    model_config = SettingsConfigDict(
        extra="ignore",
        toml_file="config.toml",
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
    )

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
