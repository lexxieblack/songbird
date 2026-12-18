"""Django settings for the Songbird dashboard.

The dashboard is a separate process that shares Songbird's configuration and Postgres database.
Django-owned tables live in the ``web`` schema; Songbird's ``public`` tables are read directly and
written only through Songbird services.
"""

import os
from pathlib import Path
from urllib.parse import unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key

from songbird.config import Settings, load_config

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parent

# config.toml and .env are resolved from the repository root, matching the bot process.
if Path.cwd() != REPO_ROOT:
    os.chdir(REPO_ROOT)

_songbird: Settings = load_config()
_web = _songbird.web
if not _web.enabled:
    raise ImproperlyConfigured(
        "The web dashboard is disabled. Set enabled = true under [web] in config.toml (and configure base_url and oauth_client_id)."
    )

SECRET_KEY = _web.secret_key or get_random_secret_key()
DEBUG = _web.debug
if not DEBUG and not _web.secret_key:
    # Sessions would silently reset on every restart; warn loudly instead of hiding it.
    import logging

    logging.getLogger("songbird.web").warning("WEB__SECRET_KEY is not set; using an ephemeral key for this process")

_base_url = urlsplit(_web.base_url)
_allowed_hosts = list(_web.allowed_hosts)
if _base_url.hostname and _base_url.hostname not in _allowed_hosts:
    _allowed_hosts.append(_base_url.hostname)
if DEBUG and not _allowed_hosts:
    _allowed_hosts.extend(["127.0.0.1", "localhost"])
ALLOWED_HOSTS = _allowed_hosts

CSRF_TRUSTED_ORIGINS = [f"{_base_url.scheme}://{_base_url.netloc}"]
SECURE_SSL_REDIRECT = _base_url.scheme == "https"
SESSION_COOKIE_SECURE = _base_url.scheme == "https"
CSRF_COOKIE_SECURE = _base_url.scheme == "https"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
X_FRAME_OPTIONS = "DENY"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.discord",
    "dashboard.apps.DashboardConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = None

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "dashboard" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "dashboard.context_processors.site",
            ],
        },
    },
]

ASGI_APPLICATION = "config.asgi.application"

_db_url = _songbird.db.url.replace("postgresql+psycopg://", "postgresql://", 1)
if _db_url.startswith("postgres://"):
    _db_url = "postgresql://" + _db_url.removeprefix("postgres://")
_parts = urlsplit(_db_url)
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(_parts.path.lstrip("/")),
        "USER": unquote(_parts.username or ""),
        "PASSWORD": unquote(_parts.password or ""),
        "HOST": _parts.hostname or "",
        "PORT": str(_parts.port or ""),
        "OPTIONS": {"options": "-c search_path=web,public"},
    }
}

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

SITE_ID = 1
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "dashboard" / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/guilds/"
ACCOUNT_LOGOUT_REDIRECT_URL = "/"
ACCOUNT_EMAIL_VERIFICATION = "none"
SOCIALACCOUNT_ONLY = True
SOCIALACCOUNT_LOGIN_ON_GET = True
SOCIALACCOUNT_ADAPTER = "dashboard.adapters.DashboardSocialAccountAdapter"
ACCOUNT_UNIQUE_EMAIL = True

_discord_apps = []
if _web.oauth_client_id:
    _discord_apps.append(
        {
            "client_id": _web.oauth_client_id,
            "secret": _web.oauth_client_secret,
            "key": "",
        }
    )

SOCIALACCOUNT_PROVIDERS = {
    "discord": {
        "APPS": _discord_apps,
        "SCOPE": ["identify", "guilds"],
        "VERIFIED_EMAIL": False,
    }
}

# Bot token and Songbird settings used by dashboard API lookups and services.
DISCORD_TOKEN = _songbird.discord_token
BOT_SETTINGS = _songbird.bot
SONGBIRD_SETTINGS = _songbird
