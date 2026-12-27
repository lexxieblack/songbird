"""The /games hub, wallet panel, and leaderboard page."""

import math
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from discord import ButtonStyle, Interaction
from discord.ui import ActionRow, DesignerView, Section, TextDisplay

from songbird.db.models.games.game import GameStats
from songbird.db.models.games.wallet import GameWallet, LedgerEntry
from songbird.games.base import GameMeta
from songbird.ui.custom_components import CallbackButton, ChannelSelect, generate_container, toggle_section

GAMES_PER_PAGE = 8


def _on_off(enabled: bool) -> str:
    return "On" if enabled else "Off"


def _signed(amount: int) -> str:
    return f"+{amount}" if amount >= 0 else str(amount)


def _reason(reason: str) -> str:
    return reason.replace("_", " ").capitalize()


def _play_button(
    meta: GameMeta,
    on_play: Callable[[Interaction, str], Awaitable[None]],
    author_id: int | None,
) -> CallbackButton:
    """Bind the game kind per button so the loop's last value cannot leak in."""

    async def play(interaction: Interaction) -> None:
        await on_play(interaction, meta.kind)

    return CallbackButton("Play", play, author_id=author_id, style=ButtonStyle.primary)


class GamesHubView(DesignerView):
    def __init__(
        self,
        wallet: GameWallet,
        ledger: Sequence[LedgerEntry],
        metas: Sequence[GameMeta],
        *,
        on_wallet: Callable[[Interaction], Awaitable[None]],
        on_claim: Callable[[Interaction], Awaitable[None]],
        on_daily: Callable[[Interaction], Awaitable[None]] | None = None,
        on_play: Callable[[Interaction, str], Awaitable[None]] | None = None,
        on_how: Callable[[Interaction], Awaitable[None]] | None = None,
        on_page: Callable[[Interaction, int], Awaitable[None]] | None = None,
        author_id: int | None = None,
        claim_available: bool = True,
        daily_available: bool = False,
        page: int = 0,
    ) -> None:
        super().__init__(timeout=300)

        total_pages = max(1, math.ceil(len(metas) / GAMES_PER_PAGE))
        page = max(0, min(page, total_pages - 1))
        start = page * GAMES_PER_PAGE
        visible = metas[start : start + GAMES_PER_PAGE]

        components: list[Any] = [
            TextDisplay(
                f"**{wallet.balance:,} eddies**\n"
                f"-# Lifetime earned: {wallet.lifetime_earned:,} · "
                f"{len(ledger)} recent transaction{'s' if len(ledger) != 1 else ''}"
            )
        ]
        if visible:
            for meta in visible:
                subtitle = f"-# {meta.players} player{'s' if meta.players != 1 else ''}"
                if meta.rated:
                    subtitle += " · rated"
                if meta.house:
                    subtitle += " · house"
                if on_play is not None:
                    components.append(
                        Section(
                            TextDisplay(f"**{meta.emoji} {meta.name}**\n{subtitle}"),
                            accessory=_play_button(meta, on_play, author_id),
                        )
                    )
                else:
                    components.append(TextDisplay(f"**{meta.emoji} {meta.name}**\n{subtitle}"))
        else:
            components.append(TextDisplay("-# The tables are being prepared. Your wallet is live now."))

        if daily_available:
            components.append(TextDisplay("**📡 Daily transmission**\n-# Five letters, six guesses, one UTC day."))

        if total_pages > 1:
            page_buttons: list[CallbackButton] = []
            if on_page is not None:
                page_buttons.append(
                    CallbackButton(
                        "Previous",
                        lambda interaction: on_page(interaction, page - 1),
                        author_id=author_id,
                        disabled=page == 0,
                    )
                )
                page_buttons.append(
                    CallbackButton(
                        "Next",
                        lambda interaction: on_page(interaction, page + 1),
                        author_id=author_id,
                        disabled=page == total_pages - 1,
                    )
                )
            if page_buttons:
                components.append(ActionRow(*page_buttons))

        buttons = [CallbackButton("Wallet", on_wallet, author_id=author_id)]
        if daily_available and on_daily is not None:
            buttons.append(CallbackButton("Daily", on_daily, author_id=author_id))
        buttons.append(
            CallbackButton(
                "Claim" if claim_available else "Claimed",
                on_claim,
                author_id=author_id,
                disabled=not claim_available,
            )
        )
        if on_how is not None:
            buttons.append(CallbackButton("How to play", on_how, author_id=author_id))
        components.append(ActionRow(*buttons))

        subtitle = "-# Daily puzzles, versus tables, and eddies"
        if total_pages > 1:
            subtitle += f"\n-# Page {page + 1} of {total_pages}"

        self.add_item(
            generate_container(
                title="## Games",
                subtitle=subtitle,
                components=components,
                delete_author_id=author_id,
            )
        )


class WalletView(DesignerView):
    def __init__(
        self,
        wallet: GameWallet,
        ledger: Sequence[LedgerEntry],
        *,
        on_claim: Callable[[Interaction], Awaitable[None]],
        on_back: Callable[[Interaction], Awaitable[None]] | None = None,
        author_id: int | None = None,
        claim_available: bool = True,
    ) -> None:
        super().__init__(timeout=300)

        if ledger:
            history = "\n".join(
                f"`{_signed(entry.delta):>6}` · {_reason(entry.reason)} · {entry.balance_after:,}" for entry in ledger
            )
        else:
            history = "-# No transactions yet."

        components: list[Any] = [
            TextDisplay(
                f"**{wallet.balance:,} eddies**\n"
                f"-# Lifetime earned: {wallet.lifetime_earned:,}\n"
                f"-# Claimed: {wallet.last_claim_on.isoformat() if wallet.last_claim_on else 'never'}"
            ),
            TextDisplay(f"**Recent transactions**\n{history}"),
        ]

        row = [
            CallbackButton(
                "Claim" if claim_available else "Claimed",
                on_claim,
                author_id=author_id,
                disabled=not claim_available,
            )
        ]
        if on_back is not None:
            row.append(CallbackButton("Back", on_back, author_id=author_id))
        components.append(ActionRow(*row))

        self.add_item(
            generate_container(
                title="## Eddies",
                subtitle="-# Game currency. No monetary value.",
                components=components,
                delete_author_id=author_id,
            )
        )


class LeaderboardView(DesignerView):
    def __init__(
        self,
        kind: str,
        title: str,
        rows: Sequence[GameStats],
        names: dict[int, str],
        *,
        offset: int,
        has_next: bool,
        on_page: Callable[[Interaction, int], Awaitable[None]],
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=300)

        if rows:
            lines = []
            for index, row in enumerate(rows, start=offset + 1):
                name = names.get(row.user_id, f"User {row.user_id}")
                lines.append(f"`{index:>2}.` **{name}** · {row.rating} · {row.wins}W {row.losses}L {row.draws}D")
            body = "\n".join(lines)
        else:
            body = "-# No ranked games yet."

        components: list[Any] = [TextDisplay(body)]
        buttons: list[CallbackButton] = []
        if offset > 0:
            buttons.append(
                CallbackButton("Previous", lambda interaction: on_page(interaction, max(0, offset - 10)), author_id=author_id)
            )
        if has_next:
            buttons.append(CallbackButton("Next", lambda interaction: on_page(interaction, offset + 10), author_id=author_id))
        if buttons:
            components.append(ActionRow(*buttons))

        self.add_item(
            generate_container(
                title=f"## {title}",
                subtitle=f"-# {kind} · page {offset // 10 + 1}",
                components=components,
                delete_author_id=author_id,
            )
        )


class GamesSettingsView(DesignerView):
    def __init__(
        self,
        enabled: bool,
        *,
        on_toggle: Callable[[Interaction, bool], Awaitable[None]],
        daily_channel_id: int | None = None,
        on_channel: Callable[[Interaction, int | None], Awaitable[None]] | None = None,
        author_id: int | None = None,
    ) -> None:
        super().__init__(timeout=300)

        components: list[Any] = [
            TextDisplay("**Server games**\n-# Turning games off hides them from the hub and blocks new tables."),
            toggle_section(
                "Games enabled",
                f"Currently {_on_off(enabled)} for this server.",
                enabled,
                on_toggle,
                author_id=author_id,
            ),
        ]

        if on_channel is not None:
            components.extend(
                [
                    TextDisplay("**Daily transmission**\n-# Post each UTC day's puzzle in this channel."),
                    ActionRow(
                        ChannelSelect(
                            placeholder="Daily post channel",
                            current=daily_channel_id,
                            on_change=on_channel,
                            author_id=author_id,
                        )
                    ),
                ]
            )

        self.add_item(
            generate_container(
                title="## Games settings",
                subtitle="-# Admin panel",
                components=components,
                delete_author_id=author_id,
            )
        )
