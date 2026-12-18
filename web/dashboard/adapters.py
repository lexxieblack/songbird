from typing import Any

from allauth.socialaccount.adapter import DefaultSocialAccountAdapter

from dashboard.oauth import store_identity


class DashboardSocialAccountAdapter(DefaultSocialAccountAdapter):
    def pre_social_login(self, request: Any, sociallogin: Any) -> None:
        super().pre_social_login(request, sociallogin)
        store_identity(
            request,
            token=sociallogin.token.token,
            discord_user_id=int(sociallogin.account.uid),
            extra_data=dict(sociallogin.account.extra_data),
        )
