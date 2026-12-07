from songbird.models.exception import SongbirdException


class GuildSettingsNotFoundError(SongbirdException):
    default_message = "Guild settings not found"


class GuildSettingsAINotFoundError(SongbirdException):
    default_message = "Guild AI settings not found"


class GuildSettingsLoggingNotFoundError(SongbirdException):
    default_message = "Guild logging settings not found"


class GuildSettingsRolesNotFoundError(SongbirdException):
    default_message = "Guild role settings not found"


class UserSettingsNotFoundError(SongbirdException):
    default_message = "User settings not found"
