"""The /games surface: hub, wallet, leaderboards, lobbies, and settings."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import discord
from discord.abc import Messageable
from discord.commands import AutocompleteContext
from discord.ext import commands

from songbird.cogs.base import BOTH_APPS, SERVER_APP, BaseCog
from songbird.db.models.games.game import GameSnapshot, GameStats, GameStatus
from songbird.db.models.games.settings import GuildGamesSettings
from songbird.db.models.games.wallet import GameWallet, LedgerEntry
from songbird.games.base import GameError, LobbyClosed
from songbird.games.daily import DAILY_EMOJI, DAILY_KIND, DAILY_NAME
from songbird.ui.games import render
from songbird.ui.games.blackjack import BetView
from songbird.ui.games.help import HelpView, entries
from songbird.ui.games.hub import GamesHubView, GamesSettingsView, LeaderboardView, WalletView
from songbird.ui.games.lobby import LobbyView, WagerModal
from songbird.ui.games.portau import animate_portau_start
from songbird.ui.games.solo import start_solo
from songbird.ui.games.transmission import DailyLeaderboardView, TransmissionView
from songbird.utils.cooldown import check_cooldown
from songbird.utils.permissions import missing_channel_permissions

if TYPE_CHECKING:
    from songbird.bot import SongbirdBot

_DAILY_PERMISSIONS = ["view_channel", "send_messages", "embed_links"]


class GamesCog(BaseCog):
    games = discord.SlashCommandGroup("games", "Games, puzzles, and eddies", **BOTH_APPS)

    def __init__(self, bot: "SongbirdBot") -> None:
        super().__init__(bot)
        # Decorator cooldowns are fixed at import time; this one tracks the configured window.
        self._lobby_cooldown: commands.CooldownMapping = commands.CooldownMapping.from_cooldown(5, 60, commands.BucketType.user)

    async def game_autocomplete(self, ctx: AutocompleteContext) -> list[discord.OptionChoice]:
        query = (ctx.value or "").strip().lower()
        metas = self.services.game.enabled_metas()
        options: list[discord.OptionChoice] = []
        if self.settings.games.enabled and (not query or query in DAILY_NAME.lower() or query in DAILY_KIND):
            options.append(discord.OptionChoice(name=f"{DAILY_EMOJI} {DAILY_NAME}", value=DAILY_KIND))
        options.extend(
            discord.OptionChoice(name=f"{meta.emoji} {meta.name}", value=meta.kind)
            for meta in metas
            if not query or query in meta.name.lower() or query in meta.kind
        )
        return options[:25]

    @games.command(name="hub", description="Open the games hub")
    async def hub(self, ctx: discord.ApplicationContext) -> None:
        if await self._blocked(ctx):
            return
        await ctx.defer(ephemeral=True)

        try:
            wallet, ledger = await self._wallet_data(ctx.author.id)
        except Exception:
            self.logger.exception("Failed to load games hub", user_id=ctx.author.id, username=ctx.author.name)
            await self.send_error(ctx, "Failed to load your wallet.")
            return

        view = self._hub_view(ctx.author.id, wallet, ledger)
        await ctx.followup.send(view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @games.command(name="howto", description="How to play a game")
    async def howto(
        self,
        ctx: discord.ApplicationContext,
        game: str | None = discord.Option(  # type: ignore[assignment]
            str,
            description="Which game",
            autocomplete=game_autocomplete,
            required=False,
            default=None,
        ),
    ) -> None:
        if await self._blocked(ctx):
            return
        await ctx.defer(ephemeral=True)

        entries_ = self._help_entries()
        if game is not None and game not in {kind for kind, _ in entries_}:
            await self.send_error(ctx, "That game is not available.")
            return
        await ctx.followup.send(
            view=HelpView(entries_, game, author_id=ctx.author.id),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @games.command(name="wallet", description="Your eddies balance and recent transactions")
    async def wallet(self, ctx: discord.ApplicationContext) -> None:
        if await self._blocked(ctx):
            return
        await ctx.defer(ephemeral=True)

        try:
            wallet, ledger = await self._wallet_data(ctx.author.id)
        except Exception:
            self.logger.exception("Failed to load wallet", user_id=ctx.author.id, username=ctx.author.name)
            await self.send_error(ctx, "Failed to load your wallet.")
            return

        view = self._wallet_view(ctx.author.id, wallet, ledger)
        await ctx.followup.send(view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @games.command(name="claim", description="Claim your daily eddies")
    async def claim(self, ctx: discord.ApplicationContext) -> None:
        if await self._blocked(ctx):
            return
        await ctx.defer(ephemeral=True)

        try:
            updated = await self._claim(ctx.author.id)
        except Exception:
            self.logger.exception("Failed to claim eddies", user_id=ctx.author.id, username=ctx.author.name)
            await self.send_error(ctx, "Failed to claim your eddies.")
            return

        if updated is None:
            await ctx.followup.send("You have already claimed today.", ephemeral=True)
            return
        await ctx.followup.send(
            f"Claimed **{self.settings.games.claim_amount:,} eddies**. Balance: **{updated.balance:,}**.",
            ephemeral=True,
        )

    @discord.slash_command(
        name=DAILY_KIND,
        description="Play today's daily word puzzle",
        **BOTH_APPS,
    )
    async def transmission(self, ctx: discord.ApplicationContext) -> None:
        if await self._blocked(ctx):
            return
        await ctx.defer(ephemeral=True)

        try:
            status = await self.services.daily.start(ctx.author.id)
        except GameError as error:
            await self.send_error(ctx, str(error))
            return
        except Exception:
            self.logger.exception("Failed to start daily transmission", user_id=ctx.author.id, username=ctx.author.name)
            await self.send_error(ctx, "The daily transmission could not be loaded.")
            return

        await ctx.followup.send(
            view=TransmissionView(status, self.services, ctx.author.id),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @games.command(name="stats", description="Your record and rating")
    async def stats(
        self,
        ctx: discord.ApplicationContext,
        user: discord.User | None = discord.Option(discord.User, description="Whose stats to show", required=False, default=None),  # type: ignore[assignment]
    ) -> None:
        if await self._blocked(ctx):
            return
        await ctx.defer(ephemeral=True)

        target = user or ctx.author
        metas = self.services.game.enabled_metas()
        guild_id = ctx.guild.id if ctx.guild is not None else None
        lines: list[str] = []
        try:
            if self.settings.games.enabled:
                daily = await self.services.daily.stats(target.id)
                lines.append(f"{DAILY_EMOJI} **{DAILY_NAME}**: {daily.current_streak} streak · {daily.total_solved} solved")
            for meta in metas:
                global_stats = await self.services.leaderboard.stats(target.id, meta.kind, None)
                guild_stats = await self.services.leaderboard.stats(target.id, meta.kind, guild_id) if guild_id else None
                lines.append(self._stats_line(meta.name, meta.emoji, global_stats, "Global"))
                if guild_id is not None:
                    lines.append(self._stats_line(meta.name, meta.emoji, guild_stats, "Server", indent=True))
        except Exception:
            self.logger.exception("Failed to load game stats", user_id=target.id, username=target.name)
            await self.send_error(ctx, "Failed to load those stats.")
            return

        if not lines:
            await ctx.followup.send("No games are enabled yet.", ephemeral=True)
            return

        await ctx.followup.send(
            content=f"### {target.display_name}\n" + "\n".join(lines),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @games.command(name="leaderboard", description="Rankings for a game")
    async def leaderboard(
        self,
        ctx: discord.ApplicationContext,
        game: str = discord.Option(str, description="Which game", autocomplete=game_autocomplete),  # type: ignore[assignment]
        scope: str = discord.Option(  # type: ignore[assignment]
            str,
            description="Global or this server",
            choices=["Global", "Server"],
            default="Global",
        ),
    ) -> None:
        if await self._blocked(ctx):
            return
        await ctx.defer(ephemeral=True)

        guild_id = ctx.guild.id if scope == "Server" and ctx.guild is not None else None
        if scope == "Server" and guild_id is None:
            await self.send_error(ctx, "Server rankings only work in a server.")
            return

        if game == DAILY_KIND:
            if not self.settings.games.enabled:
                await self.send_error(ctx, "The daily transmission is currently disabled.")
                return
            daily_view = await self._daily_leaderboard_view(guild_id, 0, ctx.author.id, ctx.guild)
            await ctx.followup.send(view=daily_view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            return

        metas = self.services.game.enabled_metas()
        if not self.services.game.enabled(game):
            await self.send_error(ctx, "That game is not available.")
            return
        meta = next(candidate for candidate in metas if candidate.kind == game)

        view = await self._leaderboard_view(
            meta.kind,
            meta.name,
            guild_id,
            0,
            ctx.author.id,
            ctx.guild,
        )
        await ctx.followup.send(view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @games.command(name="challenge", description="Challenge someone to a game")
    async def challenge(
        self,
        ctx: discord.ApplicationContext,
        user: discord.User = discord.Option(discord.User, description="Who to challenge"),  # type: ignore[assignment]
        game: str = discord.Option(str, description="Which game", autocomplete=game_autocomplete),  # type: ignore[assignment]
        bet: int = discord.Option(int, description="Eddies to wager", min_value=0, default=0),  # type: ignore[assignment]
    ) -> None:
        if await self._blocked(ctx):
            return
        await check_cooldown(self._lobby_cooldown, ctx.author, self.bot)

        if user.id == ctx.author.id:
            await self.send_error(ctx, "You cannot challenge yourself.")
            return
        if user.bot:
            await self.send_error(ctx, "You cannot challenge a bot.")
            return
        if not self.services.game.enabled(game):
            await self.send_error(ctx, "That game is not available.")
            return
        meta = self.services.game.meta(game)
        if meta.players < 2:
            await self.send_error(ctx, "That game is single-player. Open it from the games hub.")
            return

        await ctx.defer()
        guild_id = ctx.guild.id if ctx.guild is not None else None
        if guild_id is not None and ctx.guild is not None and ctx.guild.get_member(user.id) is None:
            await self.send_error(ctx, "That user is not in this server.")
            return
        if guild_id is None and not meta.dm:
            await self.send_error(ctx, "That game cannot be played in direct messages.")
            return
        channel_id = ctx.channel_id if guild_id is not None else None
        if guild_id is not None and channel_id is None:
            await self.send_error(ctx, "I cannot tell which channel this challenge belongs to.")
            return

        try:
            snapshot = await self.services.game.create_lobby(
                game,
                ctx.author.id,
                guild_id,
                channel_id,
                stake=bet if meta.stakes_money else 0,
                start=None if meta.stakes_money else (bet or None),
                invitee_id=user.id,
            )
        except GameError as error:
            await self.send_error(ctx, str(error))
            return
        except Exception:
            self.logger.exception("Failed to create challenge", user_id=ctx.author.id, username=ctx.author.name, kind=game)
            await self.send_error(ctx, "Failed to create that challenge.")
            return

        if guild_id is None:
            await self._send_dm_challenge(ctx, snapshot, user)
            return

        view = LobbyView(snapshot, self.services)

        message = await ctx.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none(), wait=True)
        if channel_id is not None:
            self.bot.add_view(view, message_id=message.id)
            await self.services.game.attach_board(snapshot.game.game_id, channel_id, message.id)

        # A component mention on a followup only highlights; the ping needs content.
        await ctx.followup.send(
            f"{user.mention} — **{ctx.author.mention}** challenged you to **{meta.emoji} {meta.name}**.",
            allowed_mentions=discord.AllowedMentions(everyone=False, users=[user], roles=False, replied_user=False),
            delete_after=600,
        )
        self.logger.info("Challenge created", user_id=ctx.author.id, username=ctx.author.name, kind=game, bet=bet)

    @games.command(name="lobby", description="Open a table anyone can join")
    async def lobby(
        self,
        ctx: discord.ApplicationContext,
        game: str = discord.Option(str, description="Which game", autocomplete=game_autocomplete),  # type: ignore[assignment]
        bet: int = discord.Option(int, description="Eddies to wager", min_value=0, default=0),  # type: ignore[assignment]
    ) -> None:
        if await self._blocked(ctx):
            return
        if ctx.guild is None:
            await self.send_error(ctx, "Open lobbies need a server. Use `/games challenge` in a DM instead.")
            return
        await check_cooldown(self._lobby_cooldown, ctx.author, self.bot)

        if not self.services.game.enabled(game):
            await self.send_error(ctx, "That game is not available.")
            return
        meta = self.services.game.meta(game)
        if meta.players < 2:
            await self.send_error(ctx, "That game is single-player. Open it from the games hub.")
            return

        channel_id = ctx.channel_id
        if channel_id is None:
            await self.send_error(ctx, "I cannot tell which channel this lobby belongs to.")
            return

        await ctx.defer()
        try:
            snapshot = await self.services.game.create_lobby(
                game,
                ctx.author.id,
                ctx.guild.id,
                channel_id,
                stake=bet if meta.stakes_money else 0,
                start=None if meta.stakes_money else (bet or None),
            )
        except GameError as error:
            await self.send_error(ctx, str(error))
            return
        except Exception:
            self.logger.exception("Failed to create lobby", user_id=ctx.author.id, username=ctx.author.name, kind=game)
            await self.send_error(ctx, "Failed to create that lobby.")
            return

        view = LobbyView(snapshot, self.services)
        message = await ctx.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none(), wait=True)
        self.bot.add_view(view, message_id=message.id)
        await self.services.game.attach_board(snapshot.game.game_id, channel_id, message.id)
        self.logger.info("Lobby created", user_id=ctx.author.id, username=ctx.author.name, kind=game, bet=bet)

    @games.command(
        name="settings",
        description="Configure games for this server",
        **SERVER_APP,
        default_member_permissions=discord.Permissions(administrator=True),
    )
    async def settings_command(self, ctx: discord.ApplicationContext) -> None:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            await self.send_error(ctx, "This command can only be used in a server.")
            return
        if not ctx.author.guild_permissions.administrator:
            await ctx.respond("You do not have permission to use this command.", ephemeral=True)
            return

        await ctx.defer(ephemeral=True)
        guild = ctx.guild
        try:
            current = await self.services.game.guild_settings(guild.id)
        except Exception:
            self.logger.exception("Failed to load games settings", guild_id=guild.id)
            await self.send_error(ctx, "Failed to load games settings.")
            return

        def render(settings: GuildGamesSettings) -> GamesSettingsView:
            return GamesSettingsView(
                settings.enabled,
                on_toggle=on_toggle,
                daily_channel_id=settings.daily_channel_id,
                on_channel=on_channel,
                author_id=ctx.author.id,
            )

        async def on_toggle(interaction: discord.Interaction, value: bool) -> None:
            nonlocal current
            await interaction.response.defer()
            try:
                current = await self.services.game.set_guild_enabled(guild.id, value)
            except Exception:
                self.logger.exception("Failed to update games settings", guild_id=guild.id, enabled=value)
                await interaction.followup.send("Failed to update that setting.", ephemeral=True)
                return
            await interaction.edit_original_response(view=render(current))

        async def on_channel(interaction: discord.Interaction, channel_id: int | None) -> None:
            nonlocal current
            await interaction.response.defer()

            if channel_id is not None and (error := missing_channel_permissions(guild, channel_id, _DAILY_PERMISSIONS)):
                await interaction.followup.send(error, ephemeral=True)
                await interaction.edit_original_response(view=render(current))
                return

            try:
                current = await self.services.daily.set_channel(guild.id, channel_id)
            except Exception:
                self.logger.exception("Failed to update daily channel", guild_id=guild.id, channel_id=channel_id)
                await interaction.followup.send("Failed to update the daily channel.", ephemeral=True)
                await interaction.edit_original_response(view=render(current))
                return

            await interaction.edit_original_response(view=render(current))

        await ctx.followup.send(view=render(current), ephemeral=True)

    async def _send_dm_challenge(
        self,
        ctx: discord.ApplicationContext,
        snapshot: GameSnapshot,
        user: discord.User,
    ) -> None:
        host_view = LobbyView(snapshot, self.services)
        host_message = await ctx.followup.send(
            view=host_view,
            allowed_mentions=discord.AllowedMentions.none(),
            wait=True,
        )
        host_channel_id = ctx.channel_id
        if host_channel_id is not None:
            self.bot.add_view(host_view, message_id=host_message.id)
            await self.services.game.attach_seat_board(
                snapshot.game.game_id,
                0,
                host_channel_id,
                host_message.id,
            )
        try:
            invitee_view = LobbyView(snapshot, self.services)
            invitee_message = await user.send(
                view=invitee_view,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.Forbidden:
            self.logger.info(
                "DM challenge failed; user has DMs closed",
                user_id=user.id,
                username=user.name,
                kind=snapshot.game.kind,
            )
            await self.services.game.leave(snapshot.game.game_id, ctx.author.id)
            await self.send_error(ctx, "I cannot message that user. They may have DMs closed.")
            return

        self.bot.add_view(invitee_view, message_id=invitee_message.id)
        await self.services.game.attach_seat_board(
            snapshot.game.game_id,
            1,
            invitee_message.channel.id,
            invitee_message.id,
        )
        self.logger.info(
            "DM challenge created",
            user_id=ctx.author.id,
            username=ctx.author.name,
            invitee_id=user.id,
            kind=snapshot.game.kind,
        )

    @staticmethod
    def _claim_available(wallet: GameWallet) -> bool:
        return wallet.last_claim_on is None or wallet.last_claim_on < datetime.now(UTC).date()

    def _hub_view(
        self,
        user_id: int,
        wallet: GameWallet,
        ledger: list[LedgerEntry],
        *,
        page: int = 0,
    ) -> GamesHubView:
        return GamesHubView(
            wallet,
            ledger,
            self.services.game.enabled_metas(),
            on_wallet=lambda interaction: self._show_wallet(interaction, user_id),
            on_claim=lambda interaction: self._claim_and_show(interaction, user_id),
            on_daily=lambda interaction: self._start_daily(interaction, user_id),
            on_play=lambda interaction, kind: self._hub_lobby(interaction, user_id, kind),
            on_how=self._how_to,
            on_page=lambda interaction, target: self._back_to_hub(interaction, user_id, page=target),
            author_id=user_id,
            claim_available=self._claim_available(wallet),
            daily_available=self.settings.games.enabled,
            page=page,
        )

    def _help_entries(self) -> list[tuple[str, str]]:
        return entries(self.services.game.enabled_metas())

    async def _how_to(self, interaction: discord.Interaction) -> None:
        author_id = interaction.user.id if interaction.user is not None else None
        await interaction.response.send_message(
            view=HelpView(self._help_entries(), author_id=author_id),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    def _wallet_view(self, user_id: int, wallet: GameWallet, ledger: list[LedgerEntry]) -> WalletView:
        return WalletView(
            wallet,
            ledger,
            on_claim=lambda interaction: self._claim_and_show(interaction, user_id),
            on_back=lambda interaction: self._back_to_hub(interaction, user_id),
            author_id=user_id,
            claim_available=self._claim_available(wallet),
        )

    async def _wallet_data(self, user_id: int) -> tuple[GameWallet, list[LedgerEntry]]:
        wallet = await self.services.wallet.get(user_id)
        ledger = await self.services.wallet.history(user_id, 10)
        return wallet, ledger

    async def _claim(self, user_id: int) -> GameWallet | None:
        return await self.services.wallet.claim(user_id, datetime.now(UTC).date())

    async def _show_wallet(self, interaction: discord.Interaction, user_id: int) -> None:
        await interaction.response.defer()
        try:
            wallet, ledger = await self._wallet_data(user_id)
        except Exception:
            self.logger.exception("Failed to refresh wallet", user_id=user_id)
            await interaction.followup.send("Failed to load your wallet.", ephemeral=True)
            return

        await interaction.edit_original_response(view=self._wallet_view(user_id, wallet, ledger))

    async def _back_to_hub(self, interaction: discord.Interaction, user_id: int, *, page: int = 0) -> None:
        await interaction.response.defer()
        try:
            wallet, ledger = await self._wallet_data(user_id)
        except Exception:
            self.logger.exception("Failed to refresh games hub", user_id=user_id)
            await interaction.followup.send("Failed to load the games hub.", ephemeral=True)
            return

        await interaction.edit_original_response(view=self._hub_view(user_id, wallet, ledger, page=page))

    async def _hub_lobby(self, interaction: discord.Interaction, user_id: int, kind: str) -> None:
        user = interaction.user
        if user is None:
            return

        try:
            await check_cooldown(self._lobby_cooldown, user, self.bot)
        except commands.CommandOnCooldown as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return

        meta = self.services.game.meta(kind)
        if meta.players < 2:
            # Acknowledge first: the wallet read can outlast the 3-second window.
            await interaction.response.defer(ephemeral=True)
            if meta.house or meta.wagering:
                await self._open_solo(interaction, user_id, kind)
            else:
                await self._start_free_play(interaction, user_id, kind)
            return

        channel = interaction.channel
        if interaction.guild is None or interaction.channel_id is None or not isinstance(channel, Messageable):
            await interaction.response.send_message(
                "Open lobbies need a server. Use `/games challenge` in a DM.",
                ephemeral=True,
            )
            return

        if meta.stakes_money:
            label = "Wager"
            placeholder = "Wager in eddies, or 0 for a free match"
            default = meta.min_bet if meta.requires_bet else 0
            minimum = meta.min_bet if meta.requires_bet else 0
        else:
            label = "Starting ceiling"
            placeholder = "How high the first roll can go"
            default = max(meta.start_default, meta.start_min)
            minimum = meta.start_min

        await interaction.response.send_modal(
            WagerModal(
                label=label,
                placeholder=placeholder,
                default=default,
                minimum=minimum,
                on_submit=lambda submit, number: self._open_hub_lobby(submit, user_id, kind, number),
            )
        )

    async def _open_hub_lobby(self, interaction: discord.Interaction, user_id: int, kind: str, number: int) -> None:
        """Post the public lobby after the interaction has been acknowledged."""
        user = interaction.user
        channel = interaction.channel
        if user is None or interaction.guild is None or interaction.channel_id is None or not isinstance(channel, Messageable):
            await interaction.followup.send(
                "Open lobbies need a server. Use `/games challenge` in a DM.",
                ephemeral=True,
            )
            return

        meta = self.services.game.meta(kind)
        try:
            snapshot = await self.services.game.create_lobby(
                kind,
                user_id,
                interaction.guild.id,
                interaction.channel_id,
                stake=number if meta.stakes_money else 0,
                start=None if meta.stakes_money else number,
            )
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            self.logger.exception("Failed to open a hub lobby", user_id=user_id, username=user.name, kind=kind)
            await interaction.followup.send("Failed to create that lobby.", ephemeral=True)
            return

        view = LobbyView(snapshot, self.services)
        try:
            message = await channel.send(view=view, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as error:
            self.logger.warning(
                "Failed to post a hub lobby",
                user_id=user_id,
                username=user.name,
                kind=kind,
                status=error.status,
                code=error.code,
                text=error.text,
            )
            await self.services.game.leave(snapshot.game.game_id, user_id)
            await interaction.followup.send("I cannot post a lobby in this channel.", ephemeral=True)
            return

        self.bot.add_view(view, message_id=message.id)
        await self.services.game.attach_board(snapshot.game.game_id, interaction.channel_id, message.id)
        self.logger.info("Hub lobby created", user_id=user_id, username=user.name, kind=kind, bet=number)

    async def _start_free_play(self, interaction: discord.Interaction, user_id: int, kind: str) -> None:
        """Open a no-stake solo board on the hub message, resuming a live one first."""
        user = interaction.user
        channel_id = interaction.channel_id
        message = interaction.message
        if user is None or channel_id is None or message is None:
            await interaction.followup.send("I cannot tell which message to use.", ephemeral=True)
            return

        started = False
        try:
            live = await self.services.game.live_game(kind, user_id)
            if live is not None and live.channel_id != channel_id:
                where = f"<#{live.channel_id}>" if interaction.guild is not None else "your DMs"
                await interaction.followup.send(f"Finish your live game in {where} first.", ephemeral=True)
                return

            if live is not None:
                snapshot: GameSnapshot | None
                if live.status is GameStatus.LOBBY:
                    snapshot = await self.services.game.start(live.game_id, user_id)
                    started = True
                else:
                    snapshot = await self.services.game.get(live.game_id)
                if snapshot is None:
                    raise LobbyClosed
                snapshot = await self.services.game.attach_board(live.game_id, channel_id, message.id)
            else:
                snapshot = await start_solo(
                    self.services,
                    kind=kind,
                    user_id=user_id,
                    guild_id=interaction.guild_id,
                    channel_id=channel_id,
                    message_id=message.id,
                )
                started = True
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            self.logger.exception(
                "Failed to open a free solo game",
                user_id=user_id,
                username=user.name,
                kind=kind,
            )
            await interaction.followup.send("That game could not be started.", ephemeral=True)
            return

        if snapshot.game.kind == "portau_solo":
            try:
                snapshot = await animate_portau_start(
                    interaction,
                    snapshot,
                    self.services,
                    client=self.bot,
                    opening=started,
                )
            except Exception:
                self.logger.exception(
                    "Failed to reveal the Portau start",
                    user_id=user_id,
                    username=user.name,
                    game_id=str(snapshot.game.game_id),
                )
                current = await self.services.game.get(snapshot.game.game_id)
                if current is not None:
                    snapshot = current

        await interaction.edit_original_response(view=render(snapshot, self.services, client=self.bot))
        self.logger.info(
            "Free solo game opened",
            user_id=user_id,
            username=user.name,
            kind=kind,
            game_id=str(snapshot.game.game_id),
        )

    async def _open_solo(self, interaction: discord.Interaction, user_id: int, kind: str) -> None:
        try:
            wallet = await self.services.wallet.get(user_id)
        except Exception:
            self.logger.exception("Failed to load a solo bet panel", user_id=user_id, kind=kind)
            await interaction.edit_original_response(content="Failed to load your wallet.")
            return

        view = BetView(self.services, wallet, user_id=user_id, guild_id=interaction.guild_id)
        # The deferred response becomes the panel, so Deal can edit this same message.
        await interaction.edit_original_response(view=view)

    async def _start_daily(self, interaction: discord.Interaction, user_id: int) -> None:
        await interaction.response.defer()
        try:
            status = await self.services.daily.start(user_id)
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        except Exception:
            self.logger.exception("Failed to start the daily transmission", user_id=user_id)
            await interaction.followup.send("The daily transmission could not be loaded. Try again later.", ephemeral=True)
            return

        await interaction.followup.send(
            view=TransmissionView(status, self.services, user_id),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def _claim_and_show(self, interaction: discord.Interaction, user_id: int) -> None:
        await interaction.response.defer()
        try:
            updated = await self._claim(user_id)
        except Exception:
            self.logger.exception("Failed to claim eddies", user_id=user_id)
            await interaction.followup.send("Failed to claim your eddies.", ephemeral=True)
            return

        if updated is None:
            await interaction.followup.send("You have already claimed today.", ephemeral=True)
            return

        wallet, ledger = await self._wallet_data(user_id)
        await interaction.edit_original_response(view=self._wallet_view(user_id, wallet, ledger))
        await interaction.followup.send(
            f"Claimed **{self.settings.games.claim_amount:,} eddies**. Balance: **{wallet.balance:,}**.",
            ephemeral=True,
        )

    async def _leaderboard_view(
        self,
        kind: str,
        name: str,
        guild_id: int | None,
        offset: int,
        author_id: int,
        guild: discord.Guild | None,
    ) -> LeaderboardView:
        rows = await self.services.leaderboard.top(kind, guild_id, limit=11, offset=offset)
        has_next = len(rows) > 10
        rows = rows[:10]
        names = await self._resolve_names([row.user_id for row in rows], guild)
        return LeaderboardView(
            kind,
            name,
            rows,
            names,
            offset=offset,
            has_next=has_next,
            on_page=lambda interaction, page: self._leaderboard_page(
                interaction,
                kind,
                name,
                guild_id,
                page,
                author_id,
                guild,
            ),
            author_id=author_id,
        )

    async def _daily_leaderboard_view(
        self,
        guild_id: int | None,
        offset: int,
        author_id: int,
        guild: discord.Guild | None,
    ) -> DailyLeaderboardView:
        user_ids = None
        if guild_id is not None and guild is not None:
            user_ids = [member.id for member in guild.members if not member.bot]
        rows = await self.services.daily.leaderboard(user_ids=user_ids, limit=11, offset=offset)
        has_next = len(rows) > 10
        rows = rows[:10]
        names = await self._resolve_names([row.user_id for row in rows], guild)
        return DailyLeaderboardView(
            rows,
            names,
            offset=offset,
            has_next=has_next,
            on_page=lambda interaction, page: self._leaderboard_page(
                interaction,
                DAILY_KIND,
                DAILY_NAME,
                guild_id,
                page,
                author_id,
                guild,
            ),
            author_id=author_id,
        )

    async def _leaderboard_page(
        self,
        interaction: discord.Interaction,
        kind: str,
        name: str,
        guild_id: int | None,
        offset: int,
        author_id: int,
        guild: discord.Guild | None,
    ) -> None:
        await interaction.response.defer()
        if kind == DAILY_KIND:
            await interaction.edit_original_response(view=await self._daily_leaderboard_view(guild_id, offset, author_id, guild))
            return
        view = await self._leaderboard_view(kind, name, guild_id, offset, author_id, guild)
        await interaction.edit_original_response(view=view)

    async def _resolve_names(
        self,
        user_ids: list[int],
        guild: discord.Guild | None,
    ) -> dict[int, str]:
        names: dict[int, str] = {}
        for user_id in user_ids:
            member = guild.get_member(user_id) if guild is not None else None
            if member is not None:
                names[user_id] = member.display_name
                continue
            user = self.bot.get_user(user_id)
            if user is None:
                try:
                    user = await self.bot.fetch_user(user_id)
                except discord.HTTPException:
                    user = None
            names[user_id] = user.display_name if user is not None else f"User {user_id}"
        return names

    @staticmethod
    def _stats_line(name: str, emoji: str, stats: GameStats | None, scope: str, *, indent: bool = False) -> str:
        wins = stats.wins if stats is not None else 0
        losses = stats.losses if stats is not None else 0
        draws = stats.draws if stats is not None else 0
        rating = stats.rating if stats is not None else 1000
        prefix = "-# " if indent else ""
        return f"{prefix}{emoji} **{name}** ({scope}): {wins}W {losses}L {draws}D · {rating}"

    async def _blocked(self, ctx: discord.ApplicationContext) -> bool:
        if self.settings.games.enabled:
            return False
        await ctx.respond("Games are currently disabled.", ephemeral=True)
        return True


def setup(bot: "SongbirdBot") -> None:
    bot.add_cog(GamesCog(bot))
