from django.apps import AppConfig


class DashboardConfig(AppConfig):
    name = "dashboard"

    def ready(self) -> None:
        from django.contrib.auth.signals import user_logged_in

        from dashboard.oauth import on_user_logged_in

        user_logged_in.connect(on_user_logged_in, dispatch_uid="dashboard_refresh_discord_identity")
