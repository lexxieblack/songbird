from songbird.models.exception import SongbirdException


class GuildSettingsNotFoundError(SongbirdException):
    default_message = "Guild settings not found"
