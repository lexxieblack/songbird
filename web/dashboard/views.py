"""Django views for the Songbird dashboard."""

import zlib
from datetime import UTC, datetime, timedelta
from typing import Any

from asgiref.sync import sync_to_async
from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from dashboard import discord_api, queries, services
from dashboard.forms import AIForm, MemoryForm, NetWatchForm, RolesForm, UserSettingsForm
from dashboard.oauth import current_discord_user, discord_user_id
from dashboard.permissions import (
    GuildAccess,
    build_guild_nav,
    build_nav,
    guild_required,
    login_required_async,
    request_access,
)
from songbird.db.models.chat.exceptions import MemoryLimitError
from songbird.db.models.chat.user_memory import MemorySource
from songbird.db.models.registry.guild_settings_ai import UpdateGuildSettingsAI
from songbird.db.models.registry.guild_settings_netwatch import UpdateGuildSettingsNetWatch
from songbird.db.models.registry.guild_settings_roles import UpdateGuildSettingsRoles
from songbird.db.models.registry.user_settings import UpdateUserSettings
from songbird.services.server_settings_validation import auto_roles_error, log_channel_error
from songbird.utils.logging import get_logger

logger = get_logger(__name__)

PERIODS = {"7": 7, "30": 30, "90": 90}
PERIOD_LABELS = {"7": "7 days", "30": "30 days", "90": "90 days"}
KIND_PALETTE = (
    "#d93a5c",
    "#6c9bd2",
    "#a27de0",
    "#c99a3d",
    "#4fa87a",
    "#3fb8c4",
    "#e883a7",
    "#b6c95f",
    "#e0814f",
    "#7d8ba6",
)


def _kind_color(kind: str) -> str:
    return KIND_PALETTE[zlib.crc32(kind.encode()) % len(KIND_PALETTE)]


def _period(request: HttpRequest) -> tuple[str, int]:
    raw = request.GET.get("period", "30")
    key = raw if raw in PERIODS else "30"
    return key, PERIODS[key]


def _day_series(since: datetime, rows: list[dict[str, Any]], key: str, days: int) -> dict[str, Any]:
    start = since.astimezone(UTC).date()
    counts = {row["day"]: int(row[key]) for row in rows}
    labels = [(start + timedelta(days=offset)) for offset in range(days)]
    return {
        "labels": [day.isoformat() for day in labels],
        "values": [counts.get(day, 0) for day in labels],
    }


@require_http_methods(["GET"])
def health(request: HttpRequest) -> HttpResponse:  # noqa: ARG001 - health check takes the request
    return HttpResponse(b"ok", content_type="text/plain")


@require_http_methods(["GET"])
async def landing(request: HttpRequest) -> HttpResponse:
    user = await request.auser()  # pyright: ignore[reportAttributeAccessIssue]
    if user.is_authenticated:
        return redirect("guild_list")
    return render(request, "dashboard/landing.html", {"nav": await build_nav(request)})


@login_required_async
@require_http_methods(["GET"])
async def guild_list(request: HttpRequest) -> HttpResponse:
    nav = await build_nav(request)
    active = set(await services.run_query(queries.active_guild_ids))
    nav["guilds"] = [entry for entry in nav["guilds"] if entry["id"] in active]
    return render(request, "dashboard/guild_list.html", {"nav": nav})


@login_required_async
@require_http_methods(["GET"])
async def me(request: HttpRequest) -> HttpResponse:
    discord_user = current_discord_user(request)
    if discord_user is None:
        return redirect("/accounts/login/")
    user_id = int(discord_user["id"])
    has_account = await services.run_query(queries.bot_user_exists, user_id)
    nav = await build_nav(request)
    context: dict[str, Any] = {"nav": nav, "discord_user": discord_user, "has_account": has_account}

    if has_account:
        web = services.get_services()
        user_settings = await web.user_settings.get(user_id)
        memories = await web.memory.list(user_id)
        page = max(_page_param(request), 1)
        ledger, ledger_total = await services.run_query(queries.ledger_page, user_id, page, 50)
        wallet = await services.run_query(queries.wallet, user_id)
        dossier = await services.run_query(queries.user_dossier, user_id)
        daily = await services.run_query(queries.daily_status, user_id)
        context.update(
            {
                "dossier": dossier,
                "daily": daily,
                "settings": user_settings,
                "settings_form": UserSettingsForm(
                    initial={
                        "chat_ephemeral": user_settings.chat_ephemeral,
                        "chat_search_enabled": user_settings.chat_search_enabled,
                        "memory_enabled": user_settings.memory_enabled,
                    }
                ),
                "memories": memories,
                "wallet": wallet,
                "ledger": ledger,
                "ledger_total": ledger_total,
                "ledger_page": page,
                "ledger_has_next": ledger_total > page * 50,
                "ledger_has_prev": page > 1,
            }
        )
    return render(request, "dashboard/me.html", context)


def _is_post(request: HttpRequest) -> bool:
    return str(request.method) == "POST"


def _page_param(request: HttpRequest) -> int:
    raw = request.GET.get("page", "1")
    if not isinstance(raw, str):
        return 1
    try:
        return int(raw)
    except ValueError:
        return 1


@login_required_async
@require_POST
async def me_settings(request: HttpRequest) -> HttpResponse:
    user_id = discord_user_id(request)
    if user_id is None:
        return redirect("/accounts/login/")
    form = UserSettingsForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Could not read those settings. Try again.")
        return redirect("me")
    patch = UpdateUserSettings(
        chat_ephemeral=form.cleaned_data["chat_ephemeral"],
        chat_search_enabled=form.cleaned_data["chat_search_enabled"],
        memory_enabled=form.cleaned_data["memory_enabled"],
    )
    try:
        await services.get_services().user_settings.update(user_id, patch)
    except Exception:
        logger.exception("Failed to update user settings", user_id=user_id)
        messages.error(request, "Saving your settings failed. Try again.")
    else:
        messages.success(request, "Saved")
    return redirect("me")


@login_required_async
@require_http_methods(["GET", "POST"])
async def memory_create(request: HttpRequest) -> HttpResponse:
    user_id = discord_user_id(request)
    if user_id is None:
        return redirect("/accounts/login/")
    nav = await build_nav(request)
    form = MemoryForm(request.POST or None)
    error: str | None = None
    if _is_post(request) and form.is_valid():
        try:
            await services.get_services().memory.create(user_id, form.cleaned_data["content"], source=MemorySource.USER)
        except MemoryLimitError:
            error = "You already have 25 memories. Delete one before adding another."
        except ValueError as exc:
            error = str(exc)
        except Exception:
            logger.exception("Failed to add memory", user_id=user_id)
            error = "Saving that memory failed. Try again."
        else:
            messages.success(request, "Memory saved")
            return redirect("me")
    return render(request, "dashboard/memory_form.html", {"nav": nav, "form": form, "error": error, "title": "Add a memory"})


@login_required_async
@require_http_methods(["GET", "POST"])
async def memory_edit(request: HttpRequest, memory_id: int) -> HttpResponse:
    user_id = discord_user_id(request)
    if user_id is None:
        return redirect("/accounts/login/")
    web = services.get_services()
    memory = await web.memory.find(memory_id, user_id)
    if memory is None:
        raise Http404("Memory not found")
    nav = await build_nav(request)
    form = MemoryForm(request.POST or None, initial={"content": memory.content})
    error: str | None = None
    if _is_post(request) and form.is_valid():
        try:
            await web.memory.update(memory_id, user_id, form.cleaned_data["content"])
        except ValueError as exc:
            error = str(exc)
        except Exception:
            logger.exception("Failed to update memory", user_id=user_id, memory_id=memory_id)
            error = "Saving that memory failed. Try again."
        else:
            messages.success(request, "Memory saved")
            return redirect("me")
    return render(
        request,
        "dashboard/memory_form.html",
        {"nav": nav, "form": form, "error": error, "title": "Edit memory", "memory": memory},
    )


@login_required_async
@require_POST
async def memory_delete(request: HttpRequest, memory_id: int) -> HttpResponse:
    user_id = discord_user_id(request)
    if user_id is None:
        return redirect("/accounts/login/")
    try:
        deleted = await services.get_services().memory.delete(memory_id, user_id)
    except Exception:
        logger.exception("Failed to delete memory", user_id=user_id, memory_id=memory_id)
        messages.error(request, "Deleting that memory failed. Try again.")
    else:
        messages.success(request, "Memory deleted" if deleted else "That memory was already gone")
    return redirect("me")


@login_required_async
@require_http_methods(["GET", "POST"])
async def memory_forget(request: HttpRequest) -> HttpResponse:
    user_id = discord_user_id(request)
    if user_id is None:
        return redirect("/accounts/login/")
    nav = await build_nav(request)
    if _is_post(request):
        try:
            count = await services.get_services().memory.delete_all(user_id)
        except Exception:
            logger.exception("Failed to forget memories", user_id=user_id)
            messages.error(request, "Could not delete your memories. Try again.")
        else:
            messages.success(request, f"Deleted {count} memories")
        return redirect("me")
    return render(request, "dashboard/memory_confirm.html", {"nav": nav})


@guild_required()
@require_http_methods(["GET"])
async def guild_overview(request: HttpRequest, guild_id: int) -> HttpResponse:
    access: GuildAccess = request_access(request)
    user_id = access.user_id
    period_key, days = _period(request)
    now = datetime.now(UTC)
    since = now - timedelta(days=days)

    activity = await services.run_query(queries.game_activity, guild_id, since)
    leaderboard = await services.run_query(queries.guild_leaderboard, guild_id, 15)
    my_stats = await services.run_query(queries.user_guild_stats, guild_id, user_id)
    wallet = await services.run_query(queries.wallet, user_id)
    daily = await services.run_query(queries.daily_status, user_id)
    nav = await build_guild_nav(request, guild_id, access)

    profiles = await sync_to_async(discord_api.member_profiles, thread_sensitive=True)(
        guild_id, [row["user_id"] for row in leaderboard]
    )
    leaders = [
        {
            **row,
            "name": profiles.get(int(row["user_id"]), {}).get("name", f"User {row['user_id']}"),
            "avatar": profiles.get(int(row["user_id"]), {}).get("avatar"),
        }
        for row in leaderboard
    ]

    top_kinds = activity["per_kind"][:10]
    other = sum(int(row["matches"]) for row in activity["per_kind"][10:])
    kind_labels = [str(row["kind"]) for row in top_kinds]
    kind_values = [int(row["matches"]) for row in top_kinds]
    kind_colors = [_kind_color(kind) for kind in kind_labels]
    if other:
        kind_labels.append("Other")
        kind_values.append(other)
        kind_colors.append("#7d8ba6")

    period_series = _day_series(since, activity["per_day"], "matches", days + 1)
    period_rows = [(label, value) for label, value in zip(period_series["labels"], period_series["values"], strict=True) if value]
    kind_rows = [
        {"kind": kind, "count": value, "color": color}
        for kind, value, color in zip(kind_labels, kind_values, kind_colors, strict=True)
    ]
    context: dict[str, Any] = {
        "nav": nav,
        "period_key": period_key,
        "period_days": days,
        "period_labels": PERIOD_LABELS,
        "periods": [(key, f"{value}d") for key, value in PERIODS.items()],
        "matches_total": activity["total"],
        "matches_finished": activity["finished"],
        "matches_abandoned": activity["abandoned"],
        "players": activity["players"],
        "finish_rate": round(100 * activity["finished"] / activity["total"]) if activity["total"] else None,
        "has_games": activity["total"] > 0,
        "leaders": leaders,
        "my_stats": my_stats,
        "wallet": wallet,
        "daily": daily,
        "chart_data": {
            "period": {"labels": period_series["labels"], "values": period_series["values"]},
            "kinds": {"labels": kind_labels, "values": kind_values, "colors": kind_colors},
        },
        "period_rows": period_rows,
        "kind_rows": kind_rows,
    }

    if access.is_admin:
        chat = await services.run_query(queries.chat_activity, guild_id, since)
        authors = await services.run_query(queries.active_authors, guild_id, since)
        actions = await services.run_query(queries.audit_actions, guild_id, since)
        recent = await services.run_query(queries.recent_audit, guild_id, 25)
        recent_ids = {int(value) for row in recent for value in (row["actor_id"], row["target_id"]) if value is not None}
        recent_names = await sync_to_async(discord_api.member_names, thread_sensitive=True)(guild_id, recent_ids)
        channel_names = await sync_to_async(discord_api.channel_names, thread_sensitive=True)(guild_id)
        role_names = await sync_to_async(discord_api.role_names, thread_sensitive=True)(guild_id)
        server_settings = await services.get_services().server_settings.get(guild_id)
        games_settings = await services.run_query(queries.guild_games_settings, guild_id)

        def _name(member_id: Any) -> str:
            if member_id is None:
                return "—"
            return recent_names.get(int(member_id), f"User {member_id}")

        chat_series = _day_series(since, chat["per_day"], "total", days + 1)
        context.update(
            {
                "chat": chat,
                "authors": authors,
                "actions": [
                    {"action": action, "label": action.replace("blackwall_", "").replace("_", " ").title(), "count": count}
                    for action, count in actions.items()
                ],
                "recent": [
                    {
                        "action": row["action"].replace("_", " ").title(),
                        "actor": _name(row["actor_id"]),
                        "target": _name(row["target_id"]),
                        "channel": channel_names.get(int(row["channel_id"]), "—") if row["channel_id"] else "—",
                        "created_at": row["created_at"],
                    }
                    for row in recent
                ],
                "chat_chart": chat_series,
                "chat_rows": [
                    (label, value) for label, value in zip(chat_series["labels"], chat_series["values"], strict=True) if value
                ],
                "summary": {
                    "mention_enabled": server_settings.ai.mention_enabled,
                    "reply_enabled": server_settings.ai.reply_enabled,
                    "member_log": channel_names.get(server_settings.netwatch.member_log_channel_id)
                    if server_settings.netwatch.member_log_channel_id
                    else None,
                    "message_log": channel_names.get(server_settings.netwatch.message_log_channel_id)
                    if server_settings.netwatch.message_log_channel_id
                    else None,
                    "voice_log": channel_names.get(server_settings.netwatch.voice_log_channel_id)
                    if server_settings.netwatch.voice_log_channel_id
                    else None,
                    "auto_roles": [role_names.get(role, str(role)) for role in server_settings.roles.auto_role_ids],
                    "keep_roles": server_settings.roles.keep_roles_enabled,
                    "games_enabled": bool(games_settings["enabled"]),
                },
            }
        )

    return render(request, "dashboard/guild_overview.html", context)


@guild_required(admin=True)
@require_http_methods(["GET", "POST"])
async def guild_settings(request: HttpRequest, guild_id: int) -> HttpResponse:
    access: GuildAccess = request_access(request)
    web = services.get_services()
    nav = await build_guild_nav(request, guild_id, access)
    tab = request.POST.get("tab") or request.GET.get("tab") or "ai"
    if tab not in {"ai", "netwatch", "roles"}:
        tab = "ai"
    settings_value = await web.server_settings.get(guild_id)

    context: dict[str, Any] = {"nav": nav, "tab": tab, "settings": settings_value}
    if tab == "ai":
        if _is_post(request):
            form = AIForm(request.POST)
            if form.is_valid():
                await web.server_settings.ensure(guild_id)
                await web.server_settings.update_ai(
                    guild_id,
                    UpdateGuildSettingsAI(
                        mention_enabled=form.cleaned_data["mention_enabled"],
                        reply_enabled=form.cleaned_data["reply_enabled"],
                    ),
                )
                messages.success(request, "Saved")
                return redirect(f"{reverse('guild_settings', args=[guild_id])}?tab=ai")
        else:
            form = AIForm(
                initial={"mention_enabled": settings_value.ai.mention_enabled, "reply_enabled": settings_value.ai.reply_enabled}
            )
        context["form"] = form
        return render(request, "dashboard/guild_settings.html", context)

    if tab == "netwatch":
        channels = await sync_to_async(discord_api.selectable_channels, thread_sensitive=True)(guild_id)
        channel_facts = await sync_to_async(discord_api.channel_facts, thread_sensitive=True)(guild_id)
        if _is_post(request):
            form = NetWatchForm(request.POST, channels=channels)
            if form.is_valid():
                error = _netwatch_error(form.cleaned_data, channel_facts)
                if error:
                    form.add_error(None, error)
                else:
                    await web.server_settings.ensure(guild_id)
                    await web.server_settings.update_netwatch(
                        guild_id,
                        UpdateGuildSettingsNetWatch(
                            member_log_channel_id=form.cleaned_data["member_log_channel_id"],
                            message_log_channel_id=form.cleaned_data["message_log_channel_id"],
                            voice_log_channel_id=form.cleaned_data["voice_log_channel_id"],
                            message_log_ignored_channel_ids=tuple(form.cleaned_data["message_log_ignored_channel_ids"]),
                            voice_log_ignored_channel_ids=tuple(form.cleaned_data["voice_log_ignored_channel_ids"]),
                        ),
                    )
                    messages.success(request, "Saved")
                    return redirect(f"{reverse('guild_settings', args=[guild_id])}?tab=netwatch")
        else:
            form = NetWatchForm(
                channels=channels,
                initial={
                    "member_log_channel_id": settings_value.netwatch.member_log_channel_id,
                    "message_log_channel_id": settings_value.netwatch.message_log_channel_id,
                    "voice_log_channel_id": settings_value.netwatch.voice_log_channel_id,
                    "message_log_ignored_channel_ids": settings_value.netwatch.message_log_ignored_channel_ids,
                    "voice_log_ignored_channel_ids": settings_value.netwatch.voice_log_ignored_channel_ids,
                },
            )
        context["form"] = form
        return render(request, "dashboard/guild_settings.html", context)

    roles = await sync_to_async(discord_api.guild_roles, thread_sensitive=True)(guild_id)
    role_facts, can_manage, top_position = await sync_to_async(discord_api.role_facts, thread_sensitive=True)(guild_id)
    role_choices = [role for role in roles if int(role["id"]) != guild_id]
    if _is_post(request):
        form = RolesForm(request.POST, roles=role_choices)
        if form.is_valid():
            error = auto_roles_error(
                form.cleaned_data["auto_role_ids"],
                role_facts,
                bot_can_manage_roles=can_manage,
                bot_top_role_position=top_position,
            )
            if error:
                form.add_error(None, error)
            else:
                await web.server_settings.ensure(guild_id)
                await web.server_settings.update_roles(
                    guild_id,
                    UpdateGuildSettingsRoles(
                        auto_role_ids=tuple(form.cleaned_data["auto_role_ids"]),
                        keep_roles_enabled=form.cleaned_data["keep_roles_enabled"],
                    ),
                )
                messages.success(request, "Saved")
                return redirect(f"{reverse('guild_settings', args=[guild_id])}?tab=roles")
    else:
        form = RolesForm(
            roles=role_choices,
            initial={
                "auto_role_ids": settings_value.roles.auto_role_ids,
                "keep_roles_enabled": settings_value.roles.keep_roles_enabled,
            },
        )
    context["form"] = form
    return render(request, "dashboard/guild_settings.html", context)


def _netwatch_error(cleaned: dict[str, Any], facts: dict[int, Any]) -> str | None:
    for field in ("member_log_channel_id", "message_log_channel_id", "voice_log_channel_id"):
        channel_id = cleaned[field]
        if channel_id is not None:
            error = log_channel_error(channel_id, facts.get(channel_id), discord_api.LOG_CHANNEL_PERMISSIONS)
            if error:
                return error
    for field in ("message_log_ignored_channel_ids", "voice_log_ignored_channel_ids"):
        for channel_id in cleaned[field]:
            if channel_id not in facts:
                return f"Channel {channel_id} does not exist. Pick another channel."
    return None
