from typing import Any

from django.conf import settings


def site(request: Any) -> dict[str, Any]:  # noqa: ARG001 - Django context processor signature
    bot = settings.BOT_SETTINGS
    return {
        "footer_terms_url": bot.terms_of_service_url,
        "footer_privacy_url": bot.privacy_policy_url,
        "footer_source_url": bot.source_code_url,
        "bot_invite_url": getattr(settings, "BOT_INVITE_URL", None),
    }
