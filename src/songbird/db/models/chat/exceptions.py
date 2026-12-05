from songbird.models.exception import SongbirdException


class ConversationNotFoundError(SongbirdException):
    default_message = "Conversation not found"
