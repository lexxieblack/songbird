from songbird.bot import SongbirdBot
from songbird.listeners.blackwall import load_blackwall_listener
from songbird.listeners.chat import load_chat
from songbird.listeners.games import load_games_listener
from songbird.listeners.guilds import load_guild_listener
from songbird.listeners.link_fixer import load_fix, unload_fix
from songbird.listeners.management import load_guild_ban_listener
from songbird.listeners.netwatch import load_netwatch_listener
from songbird.listeners.roles import load_roles_listener


def load_listeners(bot: SongbirdBot) -> None:
    load_chat(bot)
    load_fix(bot)
    load_guild_listener(bot)
    load_guild_ban_listener(bot)
    load_blackwall_listener(bot)
    load_netwatch_listener(bot)
    load_roles_listener(bot)
    load_games_listener(bot)


def unload_listeners() -> None:
    unload_fix()
