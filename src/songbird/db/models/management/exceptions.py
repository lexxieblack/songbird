from songbird.models.exception import SongbirdException


class UserBanAlreadyExistsError(SongbirdException):
    default_message = "User ban already exists"


class GuildBanAlreadyExistsError(SongbirdException):
    default_message = "Guild ban already exists"


class BlackwallAlreadyExistsError(SongbirdException):
    default_message = "Blackwall config already exists for this guild"


class BlackwallNotFoundError(SongbirdException):
    default_message = "Blackwall config not found for this guild"


class BotSettingsNotFoundError(SongbirdException):
    default_message = "Bot settings not found"
