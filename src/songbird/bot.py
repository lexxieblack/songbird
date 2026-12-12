from typing import TYPE_CHECKING

import discord
import structlog
from discord.ext import commands

from songbird.services.container import ServiceContainer, close_container
from songbird.ui.games import RENDERERS, validate_renderers

if TYPE_CHECKING:
    from songbird.config import Settings


logger = structlog.get_logger(__name__)

# Order matters: subclasses must come before their base classes.
_ERROR_MESSAGES: dict[type[BaseException], str] = {
    commands.NotOwner: "This command is only available to the bot owner.",
    commands.NoPrivateMessage: "This command cannot be used in direct messages.",
    commands.PrivateMessageOnly: "This command can only be used in direct messages.",
    commands.CheckFailure: "You are not allowed to use this bot.",
    discord.Forbidden: "The bot doesn't have permission to run this command.",
}
_GENERIC_ERROR = "An error occurred while processing your command. Please try again later."


def _expected_message(error: BaseException) -> str | None:
    """A user-facing message for normal rejections, or None for real failures."""
    if isinstance(error, commands.CommandOnCooldown):
        return f"This command is on cooldown. Please try again in {round(error.retry_after, 1)} seconds."
    if isinstance(error, commands.MissingPermissions):
        return f"You don't have permission to use this command. Missing: {', '.join(error.missing_permissions)}"
    if isinstance(error, commands.BotMissingPermissions):
        return f"I don't have the required permissions. Missing: {', '.join(error.missing_permissions)}"
    return next((message for error_type, message in _ERROR_MESSAGES.items() if isinstance(error, error_type)), None)


class SongbirdBot(discord.Bot):
    # py-cord assigns owner_id from an untyped dict, so annotate it for type checkers.
    owner_id: int | None

    def __init__(self, settings: "Settings", services: ServiceContainer) -> None:
        # Configure intents
        intents = discord.Intents.none()
        intents.members = True
        intents.messages = True
        intents.typing = True
        intents.message_content = True
        intents.guilds = True
        intents.moderation = True
        intents.voice_states = True

        # Initialise parent class with intents
        debug_guilds = [settings.bot.debug_guild_id] if settings.bot.debug_guild_id else None
        super().__init__(
            intents=intents,
            owner_id=settings.bot.owner_id,
            debug_guilds=debug_guilds,
            default_command_integration_types={
                discord.IntegrationType.guild_install,
                discord.IntegrationType.user_install,
            },
        )  # type: ignore[no-untyped-call]

        # Store settings and services
        self.settings = settings
        self.services = services
        validate_renderers(services.game.kinds(), RENDERERS)

        # Initialise logger
        self.logger = logger.bind(component="bot")

        self.logger.info("Bot initialized", owner_id=settings.bot.owner_id)

    async def apply_presence(self, status: str, activity: str | None) -> None:
        custom_activity = discord.CustomActivity(name=activity) if activity is not None else None
        await self.change_presence(status=discord.Status[status], activity=custom_activity)
        self.logger.debug("Bot presence set", status=status, activity=activity)

    async def on_ready(self) -> None:
        bot_name = self.user.name if self.user else "Unknown"
        guild_count = len(self.guilds)

        self.app_info = await self.application_info()

        try:
            stored = await self.services.bot_settings.ensure(self.settings.bot.status, self.settings.bot.activity)
        except Exception:
            self.logger.exception("Bot settings load failed, using config defaults")
            stored = None

        await self.apply_presence(
            stored.status.value if stored else self.settings.bot.status,
            stored.activity if stored else self.settings.bot.activity,
        )

        # Reconcile the guild registry, then leave banned guilds.
        await self.services.guilds.sync({guild.id for guild in self.guilds})
        banned_ids = await self.services.management.banned_guild_ids()
        for guild in self.guilds:
            if guild.id in banned_ids:
                self.logger.info("Leaving banned guild on startup", guild_id=guild.id, guild_name=guild.name)
                try:
                    await guild.leave()
                except discord.HTTPException:
                    self.logger.warning("Failed to leave guild on startup", guild_id=guild.id)

        self.logger.info("Bot ready", bot_name=bot_name, guild_count=guild_count)

    async def on_application_command_error(
        self,
        context: discord.ApplicationContext,
        exception: discord.DiscordException,
    ) -> None:
        # Get the original error if wrapped
        original_error = getattr(exception, "original", exception)

        fields: dict[str, object] = {
            "command": context.command.name if context.command else "unknown",
            "user_id": context.author.id,
            "username": context.author.name,
            "guild_id": context.guild.id if context.guild else None,
            "error": str(original_error),
            "error_type": type(original_error).__name__,
        }

        # Cooldowns and permission rejections are expected; logging them as failures buries real errors.
        if (message := _expected_message(original_error)) is not None:
            self.logger.info("command_rejected", **fields)
            await context.respond(message, ephemeral=True)
            return

        self.logger.error("command_error", **fields, exc_info=original_error)
        await context.respond(_GENERIC_ERROR, ephemeral=True)

    def load_cogs(self) -> None:
        # Import the default extensions list
        from songbird.cogs import EXTENSIONS

        self.logger.info("Loading cogs", extension_count=len(EXTENSIONS))

        for extension in EXTENSIONS:
            try:
                self.load_extension(extension)
                self.logger.info("Cog loaded", extension=extension)
            except discord.ExtensionAlreadyLoaded:
                self.logger.warning("Cog already loaded", extension=extension)
            except discord.ExtensionNotFound:
                self.logger.error("Cog not found", extension=extension)
            except discord.ExtensionFailed as exc:
                self.logger.exception(
                    "Cogs load failed",
                    extension=extension,
                    error=str(exc),
                )
            except Exception as exc:
                self.logger.exception(
                    "Cogs load unexpected error",
                    extension=extension,
                    error=str(exc),
                )

        self.logger.info("Cogs loading complete")

    async def is_owner(self, user: discord.User | discord.Member) -> bool:
        return self.owner_id is not None and user.id == self.owner_id

    async def message_owner(self, message: str) -> bool:
        if self.owner_id is None:
            self.logger.warning("Owner ID not set")
            return False
        try:
            owner = self.get_user(self.owner_id) or await self.fetch_user(self.owner_id)
        except discord.HTTPException:
            self.logger.exception("Owner fetch failed", owner_id=self.owner_id)
            return False

        try:
            await owner.send(message)
        except discord.HTTPException:
            self.logger.exception("Owner DM failed", owner_id=self.owner_id)
            return False
        return True

    async def close(self) -> None:
        self.logger.info("Bot closing")

        # Clean up services
        try:
            await close_container(self.services)
            self.logger.debug("Services closed")
        except Exception as e:
            self.logger.warning("Services close error", error=e)

        # Clean up listeners
        from songbird.listeners import unload_listeners

        unload_listeners()

        # Call parent close
        await super().close()

        self.logger.info("Bot closed")
