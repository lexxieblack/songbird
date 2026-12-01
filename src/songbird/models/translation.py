from songbird.models.exception import SongbirdException


class TranslationError(SongbirdException):
    """Raised when the translation API cannot complete a request."""

    default_message = "Translation failed"
