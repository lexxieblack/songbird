from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path

from dashboard import views

urlpatterns = [
    path("health", views.health, name="health"),
    path("", views.landing, name="landing"),
    path("accounts/", include("allauth.urls")),
    path("guilds/", views.guild_list, name="guild_list"),
    path("guilds/<int:guild_id>/", views.guild_overview, name="guild_overview"),
    path("guilds/<int:guild_id>/settings/", views.guild_settings, name="guild_settings"),
    path("me/", views.me, name="me"),
    path("me/settings/", views.me_settings, name="me_settings"),
    path("me/memory/add/", views.memory_create, name="memory_create"),
    path("me/memory/<int:memory_id>/edit/", views.memory_edit, name="memory_edit"),
    path("me/memory/<int:memory_id>/delete/", views.memory_delete, name="memory_delete"),
    path("me/memory/forget/", views.memory_forget, name="memory_forget"),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.BASE_DIR / "dashboard" / "static")
